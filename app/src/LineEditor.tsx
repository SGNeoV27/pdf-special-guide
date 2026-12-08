import { MutableRefObject, RefObject, useEffect, useRef, useState } from "react";
import type { EventBus, PDFLinkService, PDFViewer } from "pdfjs-dist/web/pdf_viewer.mjs";
import { EditState, LineInfo, lineAt, replaceLine } from "./engine";

/** A line the user clicked, and where to draw the edit box over it (in the scroll area's pixels). */
export interface LineTarget {
  page: number;
  info: LineInfo;
  left: number;
  top: number;
  width: number;
  height: number;
  /** Right edge of the page, so the box can grow while typing. */
  maxRight: number;
}

type Parts = MutableRefObject<{ viewer: PDFViewer; link: PDFLinkService; bus: EventBus } | null>;

/** In edit mode, a click on the page asks the engine which line is there. */
export function useEditClicks({
  enabled,
  docId,
  containerRef,
  parts,
  onTarget,
  onNote,
}: {
  enabled: boolean;
  docId: string;
  containerRef: RefObject<HTMLDivElement | null>;
  parts: Parts;
  onTarget: (t: LineTarget) => void;
  onNote: (note: string | null) => void;
}) {
  const handlers = useRef({ onTarget, onNote });
  handlers.current = { onTarget, onNote };

  useEffect(() => {
    const container = containerRef.current;
    if (!enabled || !container) return;
    async function onClick(e: MouseEvent) {
      const el = e.target as HTMLElement;
      if (el.closest(".line-editor")) return;
      const pageDiv = el.closest(".page") as HTMLElement | null;
      const viewer = parts.current?.viewer;
      if (!pageDiv || !viewer) return;
      const index = Number(pageDiv.dataset.pageNumber) - 1;
      const view = viewer.getPageView(index) as unknown as {
        viewport: {
          convertToPdfPoint: (x: number, y: number) => number[];
          convertToViewportPoint: (x: number, y: number) => number[];
        };
      };
      const wrap = (pageDiv.querySelector(".canvasWrapper") as HTMLElement | null) ?? pageDiv;
      const r = wrap.getBoundingClientRect();
      const [x, y] = view.viewport.convertToPdfPoint(e.clientX - r.left, e.clientY - r.top);
      try {
        const info = await lineAt(docId, index, x, y);
        if (!info.found) {
          handlers.current.onNote("There is no text there. Click on a line of text.");
          return;
        }
        const [px0, py0, px1, py1] = info.pdf_rect;
        const [a, b] = view.viewport.convertToViewportPoint(px0, py0);
        const [c, d] = view.viewport.convertToViewportPoint(px1, py1);
        const c0 = container!.getBoundingClientRect();
        const offX = r.left - c0.left + container!.scrollLeft;
        const offY = r.top - c0.top + container!.scrollTop;
        handlers.current.onTarget({
          page: index,
          info,
          left: offX + Math.min(a, c),
          top: offY + Math.min(b, d),
          width: Math.abs(c - a),
          height: Math.abs(d - b),
          maxRight: offX + r.width,
        });
      } catch (err) {
        handlers.current.onNote((err as Error).message);
      }
    }
    container.addEventListener("click", onClick);
    return () => container.removeEventListener("click", onClick);
  }, [enabled, docId, containerRef, parts]);
}

/** The box the user types in, drawn over the line being changed. */
export function LineEditor({
  docId,
  target,
  onDone,
}: {
  docId: string;
  target: LineTarget;
  onDone: (state: EditState | null, note: string | null) => void;
}) {
  const [text, setText] = useState(target.info.text);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  async function apply() {
    if (text === target.info.text) return onDone(null, null);
    setBusy(true);
    setProblem(null);
    try {
      const r = await replaceLine(docId, target.page, target.info.bbox, target.info.text, text);
      if (r.status === "ok" || r.status === "reflowed") {
        const notes = [...(r.warnings ?? [])];
        const swapped = (r.fonts ?? []).filter((f) => /metric|fallback/.test(f));
        if (swapped.length) notes.push(`Font used: ${swapped.join(", ")}.`);
        onDone(r, notes.length ? notes.join(" ") : r.status === "reflowed" ? "Changed. The paragraph was re-wrapped." : "Changed.");
      } else if (r.status === "unchanged") {
        onDone(null, null);
      } else {
        setProblem(r.warnings?.join(" ") || "This change could not be made.");
      }
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const height = Math.max(target.height, 16);
  const style = {
    left: target.left - 3,
    top: target.top - 3,
    minWidth: target.width + 6,
    maxWidth: target.maxRight - target.left,
    width: `calc(${Math.max(text.length, target.info.text.length) + 2}ch)`,
    height: height + 6,
    fontSize: height * 0.78,
    color: target.info.color,
    fontWeight: target.info.bold ? 700 : 400,
  };

  return (
    <div className="line-editor" style={{ left: style.left, top: style.top }}>
      <input
        ref={inputRef}
        aria-label="Edit line"
        value={text}
        disabled={busy}
        style={{ ...style, left: undefined, top: undefined }}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          e.stopPropagation();
          if (e.key === "Enter") void apply();
          else if (e.key === "Escape") onDone(null, null);
        }}
      />
      {problem && (
        <p className="line-editor-problem">
          {problem} <span className="muted">(Esc to cancel)</span>
        </p>
      )}
    </div>
  );
}
