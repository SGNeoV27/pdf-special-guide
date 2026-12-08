import { useEffect, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";

interface OutlineItem {
  title: string;
  dest: string | unknown[] | null;
  url?: string | null;
  items: OutlineItem[];
}

/** The file's own bookmarks (its outline), as a tree. */
export function Bookmarks({ pdf, onSelect }: { pdf: PDFDocumentProxy; onSelect: (dest: string | unknown[]) => void }) {
  const [items, setItems] = useState<OutlineItem[] | null>(null);

  useEffect(() => {
    let cancelled = false;
    pdf.getOutline().then((o) => !cancelled && setItems((o as OutlineItem[]) ?? []));
    return () => {
      cancelled = true;
    };
  }, [pdf]);

  if (items === null) return <p className="muted pad">Loading…</p>;
  if (items.length === 0) return <p className="muted pad">This file has no bookmarks.</p>;
  return <OutlineList items={items} onSelect={onSelect} />;
}

function OutlineList({ items, onSelect }: { items: OutlineItem[]; onSelect: (dest: string | unknown[]) => void }) {
  return (
    <ul className="outline">
      {items.map((item, i) => (
        <OutlineEntry key={i} item={item} onSelect={onSelect} />
      ))}
    </ul>
  );
}

function OutlineEntry({ item, onSelect }: { item: OutlineItem; onSelect: (dest: string | unknown[]) => void }) {
  const [open, setOpen] = useState(true);
  return (
    <li>
      <div className="outline-row">
        {item.items.length > 0 ? (
          <button className="twisty" onClick={() => setOpen(!open)} aria-label={open ? "Collapse" : "Expand"}>
            {open ? "▾" : "▸"}
          </button>
        ) : (
          <span className="twisty" />
        )}
        <button className="outline-title" disabled={!item.dest} onClick={() => item.dest && onSelect(item.dest)}>
          {item.title}
        </button>
      </div>
      {open && item.items.length > 0 && <OutlineList items={item.items} onSelect={onSelect} />}
    </li>
  );
}
