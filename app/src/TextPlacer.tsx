import { MutableRefObject, RefObject, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { EventBus, PDFLinkService, PDFViewer } from "pdfjs-dist/web/pdf_viewer.mjs";
import { EditState, TextStyle, addText, textStyleAt } from "./engine";

type Parts = MutableRefObject<{ viewer: PDFViewer; link: PDFLinkService; bus: EventBus } | null>;

type Viewport = {
  convertToPdfPoint: (x: number, y: number) => number[];
  convertToViewportPoint: (x: number, y: number) => number[];
};

/** Where the new text goes: page and top-left corner in PDF points (y goes up). */
interface Spot {
  page: number;
  x: number;
  y: number;
}

function geometry(parts: Parts, container: HTMLElement, page: number) {
  const view = parts.current?.viewer.getPageView(page) as unknown as { viewport: Viewport; div: HTMLElement } | undefined;
  if (!view?.div) return null;
  const wrap = (view.div.querySelector(".canvasWrapper") as HTMLElement | null) ?? view.div;
  const r = wrap.getBoundingClientRect();
  const c = container.getBoundingClientRect();
  return {
    viewport: view.viewport,
    offX: r.left - c.left + container.scrollLeft,
    offY: r.top - c.top + container.scrollTop,
  };
}

/**
 * Add text anywhere: click a spot, type, Add. The text takes the font and colour of the nearest text
 * on the page; size and bold can be changed first. Drag the grip to move the box before adding.
 */
export function TextPlacer({
  docId,
  containerRef,
  parts,
  onDone,
  onCancel,
}: {
  docId: string;
  containerRef: RefObject<HTMLDivElement | null>;
  parts: Parts;
  onDone: (state: EditState, note: string) => void;
  onCancel: () => void;
}) {
  const [spot, setSpot] = useState<Spot | null>(null);
  const [style, setStyle] = useState<TextStyle | null>(null);
  const [text, setText] = useState("");
  const [size, setSize] = useState(10);
  const [bold, setBold] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [, redraw] = useState(0);
  const boxRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const bus = parts.current?.bus;
    const again = () => redraw((n) => n + 1);
    bus?.on("scalechanging", again);
    window.addEventListener("resize", again);
    return () => {
      bus?.off("scalechanging", again);
      window.removeEventListener("resize", again);
    };
  }, [parts]);

  // Esc cancels.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);

  // Click a spot on a page (only while no box is open).
  useEffect(() => {
    const container = containerRef.current;
    if (!container || spot) return;
    async function onDown(e: MouseEvent) {
      if (e.button !== 0) return;
      const pageDiv = (e.target as HTMLElement).closest(".page") as HTMLElement | null;
      if (!pageDiv) return;
      e.preventDefault();
      const index = Number(pageDiv.dataset.pageNumber) - 1;
      const g = geometry(parts, container!, index);
      if (!g) return;
      const c = container!.getBoundingClientRect();
      const px = e.clientX - c.left + container!.scrollLeft - g.offX;
      const py = e.clientY - c.top + container!.scrollTop - g.offY;
      const [x, y] = g.viewport.convertToPdfPoint(px, py);
      try {
        const st = await textStyleAt(docId, index, x, y);
        setStyle(st);
        setSize(st.size);
        setBold(st.bold);
      } catch {
        setStyle(null);
      }
      setNote(null);
      setText("");
      setSpot({ page: index, x, y });
    }
    container.addEventListener("mousedown", onDown);
    return () => container.removeEventListener("mousedown", onDown);
  }, [spot, docId, containerRef, parts]);

  useEffect(() => {
    if (spot) setTimeout(() => boxRef.current?.focus(), 0);
  }, [spot]);

  async function add() {
    if (!spot || busy) return;
    if (!text.trim()) return setSpot(null);
    setBusy(true);
    setNote(null);
    try {
      const r = await addText(docId, spot.page, spot.x, spot.y, text, size, bold);
      if (r.status === "ok") {
        const notes = ["Text added. Use Undo (Ctrl+Z) to take it away, or Move to move it.", ...(r.warnings ?? [])];
        onDone(r, notes.join(" "));
      } else {
        setNote(r.warnings?.join(" ") || "The text could not be added.");
      }
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  // Drag the grip to move the box before adding.
  function startMove(e: React.MouseEvent) {
    if (!spot || e.button !== 0) return;
    e.preventDefault();
    const container = containerRef.current!;
    const g = geometry(parts, container, spot.page);
    if (!g) return;
    const [sx, sy] = g.viewport.convertToViewportPoint(spot.x, spot.y);
    const mx = e.clientX;
    const my = e.clientY;
    const onMove = (m: MouseEvent) => {
      const [x, y] = g.viewport.convertToPdfPoint(sx + m.clientX - mx, sy + m.clientY - my);
      setSpot({ page: spot.page, x, y });
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  const container = containerRef.current;
  const g = spot && container ? geometry(parts, container, spot.page) : null;
  let pos: { left: number; top: number; scale: number } | null = null;
  if (spot && g) {
    const [vx, vy] = g.viewport.convertToViewportPoint(spot.x, spot.y);
    const [, y1] = g.viewport.convertToViewportPoint(spot.x, spot.y - 100);
    pos = { left: g.offX + vx, top: g.offY + vy, scale: Math.abs(y1 - vy) / 100 }; // CSS pixels per point
  }

  return (
    <>
      <div className="edit-hint place-hint">
        <span>
          {note ??
            (spot
              ? `Type your text. Font: ${style?.font ?? "Helvetica"} ${style?.matched ? "(from the nearest text)" : "(no text nearby to match)"}. Ctrl+Enter or Add puts it on the page.`
              : "Click where the text should start. Esc cancels.")}
        </span>
        <button onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
      {container &&
        pos &&
        createPortal(
          <div className="text-adder" style={{ left: pos.left, top: pos.top }} onMouseDown={(e) => e.stopPropagation()}>
            <textarea
              ref={boxRef}
              aria-label="New text"
              value={text}
              disabled={busy}
              rows={Math.max(1, text.split("\n").length)}
              spellCheck
              style={{
                fontSize: Math.max(8, size * pos.scale),
                color: style?.color ?? "#000",
                fontWeight: bold ? 700 : 400,
                lineHeight: 1.2,
              }}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                e.stopPropagation();
                if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
                  e.preventDefault();
                  void add();
                } else if (e.key === "Escape") setSpot(null);
              }}
            />
            <div className="line-editor-bar">
              <span className="text-grip" title="Drag to move" onMouseDown={startMove}>
                ⠿ Move
              </span>
              <label>
                Size{" "}
                <input
                  type="number"
                  min={3}
                  max={200}
                  step={0.5}
                  value={size}
                  onChange={(e) => setSize(Number(e.target.value) || 10)}
                  style={{ width: 56 }}
                />
              </label>
              <label>
                <input type="checkbox" checked={bold} onChange={(e) => setBold(e.target.checked)} /> Bold
              </label>
              <button onClick={() => setSpot(null)} disabled={busy}>
                Cancel
              </button>
              <button className="primary" onClick={() => void add()} disabled={busy || !text.trim()}>
                {busy ? "Adding…" : "Add"}
              </button>
            </div>
          </div>,
          container,
        )}
    </>
  );
}
