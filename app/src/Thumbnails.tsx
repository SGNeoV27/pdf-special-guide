import { DragEvent, MouseEvent, useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";

const THUMB_WIDTH = 120;

interface Props {
  pdf: PDFDocumentProxy;
  /** Page on screen, counted from 1. */
  current: number;
  rotation: number;
  /** Chosen pages, counted from 0. */
  selected: number[];
  onSelect: (pages: number[]) => void;
  onGo: (page: number) => void;
  /** Drag and drop: move these pages (from 0) so they sit before `to`. Absent when pages can't be changed. */
  onMove?: (pages: number[], to: number) => void;
  onContextMenu?: (e: MouseEvent, page: number) => void;
}

/** Small page pictures, drawn only when scrolled into view. Click to go there; Ctrl/Shift-click
 *  to choose several; drag to reorder. */
export function Thumbnails({ pdf, current, rotation, selected, onSelect, onGo, onMove, onContextMenu }: Props) {
  const listRef = useRef<HTMLOListElement>(null);
  const anchor = useRef<number>(0);
  const [dropAt, setDropAt] = useState<number | null>(null);
  const dragging = useRef<number[] | null>(null);

  // Keep the current page's thumbnail in sight.
  useEffect(() => {
    listRef.current?.querySelector(`[data-page="${current}"]`)?.scrollIntoView({ block: "nearest" });
  }, [current]);

  function click(e: MouseEvent, index: number) {
    if (e.shiftKey) {
      const [a, b] = [Math.min(anchor.current, index), Math.max(anchor.current, index)];
      onSelect(Array.from({ length: b - a + 1 }, (_, i) => a + i));
    } else if (e.ctrlKey || e.metaKey) {
      onSelect(selected.includes(index) ? selected.filter((n) => n !== index) : [...selected, index]);
      anchor.current = index;
    } else {
      onSelect([index]);
      anchor.current = index;
      onGo(index + 1);
    }
  }

  function dragStart(e: DragEvent, index: number) {
    const pages = selected.includes(index) ? selected : [index];
    if (!selected.includes(index)) onSelect([index]);
    dragging.current = pages;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", pages.join(","));
  }

  function dragOver(e: DragEvent, index: number) {
    if (!dragging.current) return;
    e.preventDefault();
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    setDropAt(e.clientY < r.top + r.height / 2 ? index : index + 1);
  }

  function drop(e: DragEvent) {
    e.preventDefault();
    if (dragging.current && dropAt !== null) onMove?.(dragging.current, dropAt);
    dragging.current = null;
    setDropAt(null);
  }

  const pages = Array.from({ length: pdf.numPages }, (_, i) => i);
  return (
    <ol className="thumbs" ref={listRef} onDragLeave={() => setDropAt(null)} role="listbox" aria-multiselectable>
      {pages.map((i) => (
        <li
          key={`${i}-${rotation}`}
          data-page={i + 1}
          className={`${dropAt === i ? "drop-before" : ""} ${dropAt === i + 1 && i === pages.length - 1 ? "drop-after" : ""}`}
          draggable={!!onMove}
          onDragStart={(e) => dragStart(e, i)}
          onDragOver={(e) => dragOver(e, i)}
          onDrop={drop}
          onDragEnd={() => {
            dragging.current = null;
            setDropAt(null);
          }}
          onContextMenu={(e) => {
            if (!onContextMenu) return;
            e.preventDefault();
            if (!selected.includes(i)) onSelect([i]);
            onContextMenu(e, i);
          }}
        >
          <button
            role="option"
            aria-selected={selected.includes(i)}
            className={`${i + 1 === current ? "current" : ""} ${selected.includes(i) ? "selected" : ""}`}
            onClick={(e) => click(e, i)}
            aria-label={`Page ${i + 1}`}
          >
            <Thumb pdf={pdf} pageNumber={i + 1} rotation={rotation} />
          </button>
          <span>{i + 1}</span>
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

    canvas.style.width = `${THUMB_WIDTH}px`;
    canvas.style.aspectRatio = "1 / 1.414";

    const observer = new IntersectionObserver(
      async (entries) => {
        if (!entries.some((e) => e.isIntersecting)) return;
        observer.disconnect();
        const page = await pdf.getPage(pageNumber);
        if (cancelled) return;
        const turn = (page.rotate + rotation) % 360;
        const base = page.getViewport({ scale: 1, rotation: turn });
        const ratio = window.devicePixelRatio || 1;
        const viewport = page.getViewport({ scale: (THUMB_WIDTH / base.width) * ratio, rotation: turn });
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
