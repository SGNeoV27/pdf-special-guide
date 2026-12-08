import { useEffect, useRef } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";

const THUMB_WIDTH = 120;

/** Small page pictures, drawn only when scrolled into view. */
export function Thumbnails({
  pdf,
  current,
  rotation,
  onSelect,
}: {
  pdf: PDFDocumentProxy;
  current: number;
  rotation: number;
  onSelect: (page: number) => void;
}) {
  const listRef = useRef<HTMLOListElement>(null);

  // Keep the current page's thumbnail in sight.
  useEffect(() => {
    listRef.current?.querySelector(`[data-page="${current}"]`)?.scrollIntoView({ block: "nearest" });
  }, [current]);

  const pages = Array.from({ length: pdf.numPages }, (_, i) => i + 1);
  return (
    <ol className="thumbs" ref={listRef}>
      {pages.map((n) => (
        <li key={`${n}-${rotation}`} data-page={n}>
          <button className={n === current ? "current" : ""} onClick={() => onSelect(n)} aria-label={`Page ${n}`}>
            <Thumb pdf={pdf} pageNumber={n} rotation={rotation} />
          </button>
          <span>{n}</span>
        </li>
      ))}
    </ol>
  );
}

function Thumb({ pdf, pageNumber, rotation }: { pdf: PDFDocumentProxy; pageNumber: number; rotation: number }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current!;
    let cancelled = false;
    let renderTask: { cancel: () => void; promise: Promise<void> } | null = null;

    // Reserve the right shape before drawing, from the first page's size.
    canvas.style.width = `${THUMB_WIDTH}px`;
    canvas.style.aspectRatio = "1 / 1.414";

    const observer = new IntersectionObserver(
      async (entries) => {
        if (!entries.some((e) => e.isIntersecting)) return;
        observer.disconnect();
        const page = await pdf.getPage(pageNumber);
        if (cancelled) return;
        const base = page.getViewport({ scale: 1, rotation: (page.rotate + rotation) % 360 });
        const ratio = window.devicePixelRatio || 1;
        const viewport = page.getViewport({
          scale: (THUMB_WIDTH / base.width) * ratio,
          rotation: (page.rotate + rotation) % 360,
        });
        canvas.width = Math.floor(viewport.width);
        canvas.height = Math.floor(viewport.height);
        canvas.style.aspectRatio = `${viewport.width} / ${viewport.height}`;
        renderTask = page.render({ canvas, viewport });
        renderTask.promise.catch(() => undefined);
      },
      { rootMargin: "200px" },
    );
    observer.observe(canvas);
    return () => {
      cancelled = true;
      observer.disconnect();
      renderTask?.cancel();
    };
  }, [pdf, pageNumber, rotation]);

  return <canvas ref={canvasRef} />;
}
