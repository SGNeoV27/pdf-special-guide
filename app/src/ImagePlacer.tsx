import { MutableRefObject, RefObject, useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import type { EventBus, PDFLinkService, PDFViewer } from "pdfjs-dist/web/pdf_viewer.mjs";
import { EditState, imageAt, insertImage, moveImage, moveText, previewImage, textBlockAt } from "./engine";

type Parts = MutableRefObject<{ viewer: PDFViewer; link: PDFLinkService; bus: EventBus } | null>;

/** What the picture tool is doing: putting in a new picture, or moving one already on a page. */
export type PictureTool = { mode: "insert"; path: string; name: string } | { mode: "move" };

/** A picture's place: page index and [x0, y0, x1, y1] in PDF points (y goes up). */
interface Frame {
  page: number;
  rect: number[];
}

/** On screen, in the scroll area's pixels. */
interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

/** Size used when the user clicks instead of dragging a box (PDF points). */
const CLICK_WIDTH = 180;

type Viewport = {
  convertToPdfPoint: (x: number, y: number) => number[];
  convertToViewportPoint: (x: number, y: number) => number[];
};

function pageGeometry(parts: Parts, container: HTMLElement, page: number) {
  const viewer = parts.current?.viewer;
  if (!viewer) return null;
  const view = viewer.getPageView(page) as unknown as { viewport: Viewport; div: HTMLElement } | undefined;
  if (!view?.div) return null;
  const wrap = (view.div.querySelector(".canvasWrapper") as HTMLElement | null) ?? view.div;
  const r = wrap.getBoundingClientRect();
  const c = container.getBoundingClientRect();
  return {
    viewport: view.viewport,
    // Where the page's top-left corner is in the scroll area's pixels.
    offX: r.left - c.left + container.scrollLeft,
    offY: r.top - c.top + container.scrollTop,
    width: r.width,
    height: r.height,
  };
}

function toBox(parts: Parts, container: HTMLElement, f: Frame): Box | null {
  const g = pageGeometry(parts, container, f.page);
  if (!g) return null;
  const [a, b] = g.viewport.convertToViewportPoint(f.rect[0], f.rect[1]);
  const [c, d] = g.viewport.convertToViewportPoint(f.rect[2], f.rect[3]);
  return { left: g.offX + Math.min(a, c), top: g.offY + Math.min(b, d), width: Math.abs(c - a), height: Math.abs(d - b) };
}

function toRect(parts: Parts, container: HTMLElement, page: number, box: Box): number[] | null {
  const g = pageGeometry(parts, container, page);
  if (!g) return null;
  const [x0, y0] = g.viewport.convertToPdfPoint(box.left - g.offX, box.top - g.offY);
  const [x1, y1] = g.viewport.convertToPdfPoint(box.left - g.offX + box.width, box.top - g.offY + box.height);
  return [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
}

/** A rectangle of the picture's shape, as large as fits in `rect`, centred in it. */
function fit(rect: number[], width: number, height: number): number[] {
  const [x0, y0, x1, y1] = rect;
  const s = Math.min((x1 - x0) / width, (y1 - y0) / height);
  const w = width * s;
  const h = height * s;
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2;
  return [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2];
}

/**
 * Putting a picture on a page, or moving one that is there.
 * 1. Insert: drag a box (or click) to show where it goes. Move: click a picture.
 * 2. A frame appears: drag it to move, drag a corner to resize (Shift: change its shape).
 * 3. Place (or Enter) puts it on the page as one change that Undo takes back. Esc cancels.
 */
export function PicturePlacer({
  docId,
  tool,
  containerRef,
  parts,
  onDone,
  onCancel,
}: {
  docId: string;
  tool: PictureTool;
  containerRef: RefObject<HTMLDivElement | null>;
  parts: Parts;
  onDone: (state: EditState, note: string) => void;
  onCancel: () => void;
}) {
  const [clearWhite, setClearWhite] = useState(true);
  const [preview, setPreview] = useState<{ src: string; width: number; height: number } | null>(null);
  const [frame, setFrame] = useState<Frame | null>(null);
  const [from, setFrom] = useState<{ x: number; y: number; rect: number[]; text: boolean } | null>(null); // what is being moved
  const [band, setBand] = useState<Box | null>(null);
  const [live, setLive] = useState<Box | null>(null); // the frame while it is dragged
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [, redraw] = useState(0);

  // Start again whenever the tool changes.
  useEffect(() => {
    setFrame(null);
    setFrom(null);
    setBand(null);
    setNote(null);
    setPreview(null);
  }, [tool]);

  // The new picture's preview (again when the see-through choice changes).
  useEffect(() => {
    if (tool.mode !== "insert") return;
    let stop = false;
    previewImage(tool.path, clearWhite)
      .then((p) => !stop && setPreview({ src: `data:image/png;base64,${p.png_base64}`, width: p.width, height: p.height }))
      .catch((e) => {
        if (!stop) setNote((e as Error).message);
      });
    return () => {
      stop = true;
    };
  }, [tool, clearWhite]);

  // Follow zoom and layout changes.
  useEffect(() => {
    const bus = parts.current?.bus;
    const again = () => redraw((n) => n + 1);
    bus?.on("scalechanging", again);
    bus?.on("pagerendered", again);
    window.addEventListener("resize", again);
    return () => {
      bus?.off("scalechanging", again);
      bus?.off("pagerendered", again);
      window.removeEventListener("resize", again);
    };
  }, [parts]);

  const place = useCallback(async () => {
    if (!frame || busy) return;
    setBusy(true);
    setNote(null);
    try {
      if (tool.mode === "insert") {
        const state = await insertImage(docId, frame.page, frame.rect, tool.path, clearWhite, true);
        onDone(state, `Picture added to page ${frame.page + 1}. Use Undo (Ctrl+Z) to take it away again.`);
      } else if (from?.text) {
        const r = await moveText(docId, frame.page, from.x, from.y, frame.rect[0] - from.rect[0], frame.rect[1] - from.rect[1]);
        if (r.status !== "ok") {
          setNote(r.warnings?.join(" ") || "The text could not be moved.");
          return;
        }
        onDone(r, ["Text moved. Use Undo (Ctrl+Z) to put it back.", ...(r.warnings ?? [])].join(" "));
      } else if (from) {
        const state = await moveImage(docId, frame.page, from.x, from.y, frame.rect);
        onDone(state, "Picture moved. Use Undo (Ctrl+Z) to put it back.");
      }
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [frame, busy, tool, from, docId, clearWhite, onDone]);

  // Enter places, Esc cancels.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCancel();
      else if (e.key === "Enter" && frame) {
        e.preventDefault();
        void place();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [frame, place, onCancel]);

  // Step 1: choose where (insert: drag or click; move: click a picture).
  useEffect(() => {
    const container = containerRef.current;
    if (!container || frame) return;
    let drag: { pageDiv: HTMLElement; index: number; x: number; y: number } | null = null;
    const inContainer = (cx: number, cy: number) => {
      const c = container.getBoundingClientRect();
      return { x: cx - c.left + container.scrollLeft, y: cy - c.top + container.scrollTop };
    };

    async function onDown(e: MouseEvent) {
      if (e.button !== 0) return;
      const pageDiv = (e.target as HTMLElement).closest(".page") as HTMLElement | null;
      if (!pageDiv) return;
      e.preventDefault(); // no text selection while choosing
      const index = Number(pageDiv.dataset.pageNumber) - 1;
      if (tool.mode === "move") {
        const g = pageGeometry(parts, container!, index);
        if (!g) return;
        const p = inContainer(e.clientX, e.clientY);
        const [x, y] = g.viewport.convertToPdfPoint(p.x - g.offX, p.y - g.offY);
        try {
          const found = await imageAt(docId, index, x, y);
          if (!found.found || !found.pdf_rect) {
            // Not a picture: perhaps a block of text.
            const block = await textBlockAt(docId, index, x, y);
            if (block.found && block.pdf_rect) {
              setNote(null);
              setFrom({ x, y, rect: block.pdf_rect, text: true });
              setPreview(null);
              setFrame({ page: index, rect: block.pdf_rect });
              return;
            }
            setNote(found.reason ?? "There is no picture or text there. Click on a picture or some text.");
            return;
          }
          setNote(null);
          setFrom({ x, y, rect: found.pdf_rect, text: false });
          setPreview({ src: `data:image/png;base64,${found.png_base64}`, width: found.width ?? 1, height: found.height ?? 1 });
          setFrame({ page: index, rect: found.pdf_rect });
        } catch (err) {
          setNote((err as Error).message);
        }
        return;
      }
      drag = { pageDiv, index, x: e.clientX, y: e.clientY };
      const p = inContainer(e.clientX, e.clientY);
      setBand({ left: p.x, top: p.y, width: 0, height: 0 });
    }

    function onMove(e: MouseEvent) {
      if (!drag) return;
      const r = drag.pageDiv.getBoundingClientRect();
      const a = inContainer(drag.x, drag.y);
      const b = inContainer(Math.min(Math.max(e.clientX, r.left), r.right), Math.min(Math.max(e.clientY, r.top), r.bottom));
      setBand({ left: Math.min(a.x, b.x), top: Math.min(a.y, b.y), width: Math.abs(b.x - a.x), height: Math.abs(b.y - a.y) });
    }

    function onUp(e: MouseEvent) {
      if (!drag) return;
      const d = drag;
      drag = null;
      setBand(null);
      const g = pageGeometry(parts, container!, d.index);
      if (!g || !preview) return;
      const a = inContainer(d.x, d.y);
      const r = d.pageDiv.getBoundingClientRect();
      const b = inContainer(Math.min(Math.max(e.clientX, r.left), r.right), Math.min(Math.max(e.clientY, r.top), r.bottom));
      let rect: number[];
      if (Math.abs(b.x - a.x) < 8 || Math.abs(b.y - a.y) < 8) {
        // A click: signature size, centred where the user clicked.
        const [x, y] = g.viewport.convertToPdfPoint(a.x - g.offX, a.y - g.offY);
        const h = (CLICK_WIDTH * preview.height) / preview.width;
        rect = [x - CLICK_WIDTH / 2, y - h / 2, x + CLICK_WIDTH / 2, y + h / 2];
      } else {
        const box = { left: Math.min(a.x, b.x), top: Math.min(a.y, b.y), width: Math.abs(b.x - a.x), height: Math.abs(b.y - a.y) };
        rect = fit(toRect(parts, container!, d.index, box)!, preview.width, preview.height);
      }
      setFrame({ page: d.index, rect });
    }

    container.addEventListener("mousedown", onDown);
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      container.removeEventListener("mousedown", onDown);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [tool, frame, preview, docId, containerRef, parts]);

  // Step 2: move and resize the frame.
  function startDrag(e: React.MouseEvent, handle: "move" | "nw" | "ne" | "sw" | "se") {
    if (e.button !== 0 || !frame || busy) return;
    e.preventDefault();
    e.stopPropagation();
    const container = containerRef.current!;
    const start = toBox(parts, container, frame);
    const g = pageGeometry(parts, container, frame.page);
    if (!start || !g) return;
    const sx = e.clientX;
    const sy = e.clientY;
    const ratio = start.width / Math.max(1, start.height);
    let current = start;
    const onMove = (m: MouseEvent) => {
      const dx = m.clientX - sx;
      const dy = m.clientY - sy;
      let { left, top, width, height } = start;
      if (handle === "move") {
        left = Math.min(Math.max(left + dx, g.offX), g.offX + g.width - width);
        top = Math.min(Math.max(top + dy, g.offY), g.offY + g.height - height);
      } else {
        const right = handle === "ne" || handle === "se";
        const bottom = handle === "sw" || handle === "se";
        width = Math.max(12, right ? start.width + dx : start.width - dx);
        height = Math.max(8, bottom ? start.height + dy : start.height - dy);
        if (!m.shiftKey) {
          // Keep the picture's shape: follow whichever way the mouse moved more.
          if (width / ratio > height) height = width / ratio;
          else width = height * ratio;
        }
        // Stay on the page.
        const maxW = right ? g.offX + g.width - start.left : start.left + start.width - g.offX;
        const maxH = bottom ? g.offY + g.height - start.top : start.top + start.height - g.offY;
        if (width > maxW) {
          width = maxW;
          if (!m.shiftKey) height = width / ratio;
        }
        if (height > maxH) {
          height = maxH;
          if (!m.shiftKey) width = height * ratio;
        }
        left = right ? start.left : start.left + start.width - width;
        top = bottom ? start.top : start.top + start.height - height;
      }
      current = { left, top, width, height };
      setLive(current);
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      setLive(null);
      const rect = toRect(parts, container, frame.page, current);
      if (rect) setFrame({ page: frame.page, rect });
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  const container = containerRef.current;
  const box = live ?? (frame && container ? toBox(parts, container, frame) : null);
  const hint = frame && from?.text
    ? "Drag the box to move the text. Enter or Place puts it there."
    : frame
    ? "Drag the picture to move it, or a corner to resize it (hold Shift to change its shape). Enter or Place puts it on the page."
    : tool.mode === "insert"
      ? `Drag a box on the page where "${tool.name}" should go, or click to place it. Esc cancels.`
      : "Click a picture or some text to move it. Esc cancels.";

  return (
    <>
      <div className="edit-hint place-hint">
        <span>{note ?? hint}</span>
        {tool.mode === "insert" && (
          <label>
            <input type="checkbox" checked={clearWhite} onChange={(e) => setClearWhite(e.target.checked)} /> Make white
            background see-through
          </label>
        )}
        {frame && (
          <button className="primary" onClick={() => void place()} disabled={busy}>
            {busy ? "Placing…" : "Place"}
          </button>
        )}
        <button onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
      {container &&
        createPortal(
          <>
            {band && <div className="image-band" style={band} />}
            {box && (preview || from?.text) && (
              <div
                className={`picture-frame ${from?.text ? "text-frame" : ""}`}
                style={box}
                onMouseDown={(e) => startDrag(e, "move")}
                title={from?.text ? "Drag to move the text." : "Drag to move. Drag a corner to resize."}
              >
                {preview && <img src={preview.src} alt="" draggable={false} />}
                {!from?.text &&
                  (["nw", "ne", "sw", "se"] as const).map((h) => (
                    <span key={h} className={`picture-handle ${h}`} onMouseDown={(e) => startDrag(e, h)} />
                  ))}
              </div>
            )}
          </>,
          container,
        )}
    </>
  );
}
