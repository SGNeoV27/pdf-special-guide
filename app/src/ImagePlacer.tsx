import { MutableRefObject, RefObject, useEffect, useRef, useState } from "react";
import type { EventBus, PDFLinkService, PDFViewer } from "pdfjs-dist/web/pdf_viewer.mjs";
import { EditState, insertImage } from "./engine";

type Parts = MutableRefObject<{ viewer: PDFViewer; link: PDFLinkService; bus: EventBus } | null>;

/** A picture waiting to be put on a page. */
export interface Placing {
  path: string;
  name: string;
  clearWhite: boolean;
}

/** Size used when the user clicks instead of dragging a box (PDF points). */
const CLICK_BOX = { width: 180, height: 70 };

type Viewport = {
  convertToPdfPoint: (x: number, y: number) => number[];
};

/** While a picture is waiting, dragging a box on a page (or clicking) puts it there. */
export function ImagePlacer({
  docId,
  placing,
  containerRef,
  parts,
  onDone,
  onProblem,
}: {
  docId: string;
  placing: Placing;
  containerRef: RefObject<HTMLDivElement | null>;
  parts: Parts;
  onDone: (state: EditState, page: number) => void;
  onProblem: (message: string) => void;
}) {
  const [band, setBand] = useState<{ left: number; top: number; width: number; height: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const latest = useRef({ placing, onDone, onProblem, busy });
  latest.current = { placing, onDone, onProblem, busy };

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    let drag: { pageDiv: HTMLElement; index: number; x: number; y: number } | null = null;

    const inContainer = (clientX: number, clientY: number) => {
      const c = container.getBoundingClientRect();
      return { x: clientX - c.left + container.scrollLeft, y: clientY - c.top + container.scrollTop };
    };

    function onDown(e: MouseEvent) {
      if (e.button !== 0 || latest.current.busy) return;
      const pageDiv = (e.target as HTMLElement).closest(".page") as HTMLElement | null;
      if (!pageDiv) return;
      e.preventDefault(); // no text selection while drawing the box
      drag = { pageDiv, index: Number(pageDiv.dataset.pageNumber) - 1, x: e.clientX, y: e.clientY };
      const p = inContainer(e.clientX, e.clientY);
      setBand({ left: p.x, top: p.y, width: 0, height: 0 });
    }

    function onMove(e: MouseEvent) {
      if (!drag) return;
      // Keep the box on its page.
      const r = drag.pageDiv.getBoundingClientRect();
      const cx = Math.min(Math.max(e.clientX, r.left), r.right);
      const cy = Math.min(Math.max(e.clientY, r.top), r.bottom);
      const a = inContainer(drag.x, drag.y);
      const b = inContainer(cx, cy);
      setBand({ left: Math.min(a.x, b.x), top: Math.min(a.y, b.y), width: Math.abs(b.x - a.x), height: Math.abs(b.y - a.y) });
    }

    async function onUp(e: MouseEvent) {
      if (!drag) return;
      const d = drag;
      drag = null;
      const viewer = parts.current?.viewer;
      if (!viewer) return setBand(null);
      const view = viewer.getPageView(d.index) as unknown as { viewport: Viewport };
      const wrap = (d.pageDiv.querySelector(".canvasWrapper") as HTMLElement | null) ?? d.pageDiv;
      const r = wrap.getBoundingClientRect();
      const cx = Math.min(Math.max(e.clientX, r.left), r.right);
      const cy = Math.min(Math.max(e.clientY, r.top), r.bottom);
      const [x0, y0] = view.viewport.convertToPdfPoint(d.x - r.left, d.y - r.top);
      const [x1, y1] = view.viewport.convertToPdfPoint(cx - r.left, cy - r.top);
      let rect = [x0, y0, x1, y1];
      if (Math.abs(cx - d.x) < 8 || Math.abs(cy - d.y) < 8) {
        // A click: a signature-sized box centred where the user clicked.
        rect = [x0 - CLICK_BOX.width / 2, y0 - CLICK_BOX.height / 2, x0 + CLICK_BOX.width / 2, y0 + CLICK_BOX.height / 2];
      }
      const { placing: p, onDone: done, onProblem: problem } = latest.current;
      setBusy(true);
      try {
        const state = await insertImage(docId, d.index, rect, p.path, p.clearWhite);
        done(state, d.index);
      } catch (err) {
        problem((err as Error).message);
      } finally {
        setBusy(false);
        setBand(null);
      }
    }

    container.addEventListener("mousedown", onDown);
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      container.removeEventListener("mousedown", onDown);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [docId, containerRef, parts]);

  if (!band) return null;
  return (
    <div className="image-band" style={band}>
      {busy ? "Placing…" : placing.name}
    </div>
  );
}
