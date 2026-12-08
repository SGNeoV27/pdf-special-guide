import "./pdfjs-setup";
import { KeyboardEvent as ReactKeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { openUrl } from "@tauri-apps/plugin-opener";
import { AnnotationMode, type PDFDocumentProxy } from "pdfjs-dist";
import { EventBus, PDFFindController, PDFLinkService, PDFViewer, ScrollMode, SpreadMode } from "pdfjs-dist/web/pdf_viewer.mjs";
import "pdfjs-dist/web/pdf_viewer.css";
import { PDFJS_ASSETS, pdfjsLib } from "./pdfjs-setup";
import { MAX_SCALE, MIN_SCALE, ZOOM_PERCENTAGES, ZOOM_PRESETS, clampPage, rotate, zoomLabel } from "./zoom";
import { Thumbnails } from "./Thumbnails";
import { Bookmarks } from "./Bookmarks";
import { onViewerCommand } from "./viewerCommands";

type ViewMode = "continuous" | "single" | "two";
type SidebarTab = "pages" | "bookmarks";

interface Props {
  docId: string;
  password?: string;
  active: boolean;
}

/** One document's pages, toolbar and side panel. Text can be selected, copied and searched. */
export function Viewer({ docId, password, active }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const parts = useRef<{ viewer: PDFViewer; link: PDFLinkService; bus: EventBus } | null>(null);

  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [pageInput, setPageInput] = useState("1");
  const [scale, setScale] = useState({ value: "page-width", scale: 1 });
  const [rotation, setRotation] = useState(0);
  const [mode, setMode] = useState<ViewMode>("continuous");
  const [sidebar, setSidebar] = useState<SidebarTab | null>("pages");
  const [hasOutline, setHasOutline] = useState(false);
  const [query, setQuery] = useState("");
  const [matchCase, setMatchCase] = useState(false);
  const [matches, setMatches] = useState<{ current: number; total: number } | null>(null);

  // Build the viewer once, then load this document into it.
  useEffect(() => {
    const container = containerRef.current!;
    const bus = new EventBus();
    const link = new PDFLinkService({ eventBus: bus });
    const find = new PDFFindController({ eventBus: bus, linkService: link });
    const viewer = new PDFViewer({
      container,
      viewer: viewerRef.current!,
      eventBus: bus,
      linkService: link,
      findController: find,
      annotationMode: AnnotationMode.ENABLE,
      // Respect the file's own rule on copying text.
      enablePermissions: true,
      removePageBorders: false,
    });
    link.setViewer(viewer);
    parts.current = { viewer, link, bus };

    bus.on("pagesinit", () => {
      viewer.currentScaleValue = "page-width";
    });
    bus.on("pagechanging", (e: { pageNumber: number }) => {
      setPage(e.pageNumber);
      setPageInput(String(e.pageNumber));
    });
    bus.on("scalechanging", (e: { scale: number; presetValue?: string }) =>
      setScale({ value: e.presetValue ?? String(e.scale), scale: e.scale }),
    );
    bus.on("rotationchanging", (e: { pagesRotation: number }) => setRotation(e.pagesRotation));
    const onCount = (e: { matchesCount: { current: number; total: number } }) => setMatches(e.matchesCount);
    bus.on("updatefindmatchescount", onCount);
    bus.on("updatefindcontrolstate", (e: { matchesCount?: { current: number; total: number } }) => {
      if (e.matchesCount) setMatches(e.matchesCount);
    });

    let cancelled = false;
    let task: ReturnType<typeof pdfjsLib.getDocument> | null = null;
    (async () => {
      try {
        const bytes = await invoke<ArrayBuffer>("document_bytes", { docId });
        if (cancelled) return;
        task = pdfjsLib.getDocument({ data: new Uint8Array(bytes), password, ...PDFJS_ASSETS });
        const doc = await task.promise;
        if (cancelled) return;
        viewer.setDocument(doc);
        link.setDocument(doc);
        setPdf(doc);
        const outline = await doc.getOutline();
        if (!cancelled) setHasOutline(!!outline && outline.length > 0);
      } catch (e) {
        if (!cancelled) setError((e as { message?: string }).message ?? String(e));
      }
    })();

    return () => {
      cancelled = true;
      parts.current = null;
      viewer.setDocument(null as unknown as PDFDocumentProxy);
      void task?.destroy();
    };
  }, [docId, password]);

  // Fit-to-width and fit-page follow the window size.
  useEffect(() => {
    const container = containerRef.current!;
    const observer = new ResizeObserver(() => {
      const v = parts.current?.viewer;
      if (v && v.pagesCount && ZOOM_PRESETS.some((p) => p.value === v.currentScaleValue)) {
        v.currentScaleValue = v.currentScaleValue;
      }
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, []);

  // Ctrl + mouse wheel zooms, like other PDF readers.
  useEffect(() => {
    const container = containerRef.current!;
    function onWheel(e: WheelEvent) {
      if (!e.ctrlKey || !parts.current) return;
      e.preventDefault();
      const v = parts.current.viewer;
      if (e.deltaY < 0) v.increaseScale({ steps: 1 });
      else v.decreaseScale({ steps: 1 });
    }
    container.addEventListener("wheel", onWheel, { passive: false });
    return () => container.removeEventListener("wheel", onWheel);
  }, []);

  // Web links in the document open in the user's browser, never inside the app.
  useEffect(() => {
    const container = containerRef.current!;
    function onClick(e: MouseEvent) {
      const a = (e.target as HTMLElement).closest("a");
      const href = a?.getAttribute("href") ?? "";
      if (/^(https?:|mailto:)/i.test(href)) {
        e.preventDefault();
        e.stopPropagation();
        void openUrl(href);
      }
    }
    container.addEventListener("click", onClick, true);
    return () => container.removeEventListener("click", onClick, true);
  }, []);

  const pageCount = pdf?.numPages ?? 0;
  const zoomIn = () => parts.current?.viewer.increaseScale({ steps: 1 });
  const zoomOut = () => parts.current?.viewer.decreaseScale({ steps: 1 });
  const setZoom = (value: string) => {
    if (parts.current) parts.current.viewer.currentScaleValue = value;
  };
  const turn = (delta: 90 | -90) => {
    if (parts.current) parts.current.viewer.pagesRotation = rotate(parts.current.viewer.pagesRotation, delta);
  };
  const goTo = useCallback((n: number) => {
    if (parts.current) parts.current.viewer.currentPageNumber = n;
  }, []);
  const changeMode = (m: ViewMode) => {
    const v = parts.current?.viewer;
    if (!v) return;
    v.scrollMode = m === "single" ? ScrollMode.PAGE : ScrollMode.VERTICAL;
    v.spreadMode = m === "two" ? SpreadMode.ODD : SpreadMode.NONE;
    setMode(m);
  };

  const search = useCallback(
    (again: boolean, backwards = false) => {
      parts.current?.bus.dispatch("find", {
        source: null,
        type: again ? "again" : "",
        query,
        caseSensitive: matchCase,
        entireWord: false,
        highlightAll: true,
        findPrevious: backwards,
        matchDiacritics: false,
      });
    },
    [query, matchCase],
  );

  useEffect(() => {
    if (query) search(false);
    else {
      setMatches(null);
      parts.current?.bus.dispatch("findbarclose", { source: null });
    }
  }, [query, matchCase, search]);

  async function toggleFullScreen() {
    const win = getCurrentWindow();
    await win.setFullscreen(!(await win.isFullscreen()));
  }

  // Shortcuts that act on the visible document only.
  useEffect(() => {
    if (!active) return;
    function onKey(e: KeyboardEvent) {
      const ctrl = e.ctrlKey || e.metaKey;
      if (ctrl && e.key.toLowerCase() === "f") {
        e.preventDefault();
        searchRef.current?.focus();
        searchRef.current?.select();
      } else if (ctrl && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        zoomIn();
      } else if (ctrl && e.key === "-") {
        e.preventDefault();
        zoomOut();
      } else if (ctrl && e.key === "0") {
        e.preventDefault();
        setZoom("page-width");
      } else if (e.key === "F11") {
        e.preventDefault();
        void toggleFullScreen();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active]);

  // A tab that was hidden may have missed a resize.
  useEffect(() => {
    const v = parts.current?.viewer;
    if (active && v?.pagesCount) {
      v.currentScaleValue = v.currentScaleValue;
      containerRef.current?.focus({ preventScroll: true });
    }
  }, [active]);

  function selectAllText() {
    const container = containerRef.current;
    if (!container) return;
    const range = document.createRange();
    range.selectNodeContents(viewerRef.current!);
    const sel = window.getSelection();
    sel?.removeAllRanges();
    sel?.addRange(range);
  }

  // Commands from the menu bar, for the visible document only.
  useEffect(() => {
    if (!active) return;
    return onViewerCommand((cmd) => {
      switch (cmd) {
        case "zoom-in": return zoomIn();
        case "zoom-out": return zoomOut();
        case "fit-width": return setZoom("page-width");
        case "fit-page": return setZoom("page-fit");
        case "actual-size": return setZoom("page-actual");
        case "rotate-left": return turn(-90);
        case "rotate-right": return turn(90);
        case "layout-continuous": return changeMode("continuous");
        case "layout-single": return changeMode("single");
        case "layout-two": return changeMode("two");
        case "toggle-sidebar": return setSidebar((s) => (s ? null : "pages"));
        case "first-page": return goTo(1);
        case "last-page": return goTo(pageCount);
        case "find":
          searchRef.current?.focus();
          searchRef.current?.select();
          return;
        case "select-all": return selectAllText();
        case "copy":
          document.execCommand("copy");
          return;
      }
    });
  });

  // Ctrl+A in the pages selects the document's text, not the whole window.
  useEffect(() => {
    const container = containerRef.current!;
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
        e.preventDefault();
        selectAllText();
      }
    }
    container.addEventListener("keydown", onKey);
    return () => container.removeEventListener("keydown", onKey);
  }, []);

  function onSearchKey(e: ReactKeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      search(true, e.shiftKey);
    } else if (e.key === "Escape") {
      setQuery("");
      containerRef.current?.focus();
    }
  }

  const zoomIsCustom = !ZOOM_PRESETS.some((p) => p.value === scale.value);

  return (
    <div className="viewer">
      <div className="viewer-toolbar" role="toolbar" aria-label="View">
        <button
          className={sidebar ? "on" : ""}
          onClick={() => setSidebar(sidebar ? null : "pages")}
          title="Show or hide the side panel"
        >
          ☰
        </button>
        <span className="sep" />
        <button onClick={() => goTo(page - 1)} disabled={page <= 1} title="Previous page">
          ▲
        </button>
        <button onClick={() => goTo(page + 1)} disabled={page >= pageCount} title="Next page">
          ▼
        </button>
        <input
          className="page-input"
          aria-label="Page number"
          value={pageInput}
          onChange={(e) => setPageInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && goTo(clampPage(pageInput, pageCount, page))}
          onBlur={() => setPageInput(String(page))}
        />
        <span className="muted">of {pageCount || "…"}</span>
        <span className="sep" />
        <button onClick={zoomOut} disabled={scale.scale <= MIN_SCALE} title="Zoom out (Ctrl+-)">
          −
        </button>
        <select aria-label="Zoom" value={zoomIsCustom ? "custom" : scale.value} onChange={(e) => setZoom(e.target.value)}>
          {ZOOM_PRESETS.map((p) => (
            <option key={p.value} value={p.value}>
              {p.label}
            </option>
          ))}
          {ZOOM_PERCENTAGES.map((pct) => (
            <option key={pct} value={String(pct / 100)}>
              {pct}%
            </option>
          ))}
          {zoomIsCustom && (
            <option value="custom" hidden>
              {zoomLabel(scale.value, scale.scale)}
            </option>
          )}
        </select>
        <button onClick={zoomIn} disabled={scale.scale >= MAX_SCALE} title="Zoom in (Ctrl++)">
          +
        </button>
        <span className="sep" />
        <button onClick={() => turn(-90)} title="Turn view left">
          ⟲
        </button>
        <button onClick={() => turn(90)} title="Turn view right">
          ⟳
        </button>
        <select aria-label="Page layout" value={mode} onChange={(e) => changeMode(e.target.value as ViewMode)}>
          <option value="continuous">Continuous</option>
          <option value="single">Single page</option>
          <option value="two">Two pages</option>
        </select>
        <button onClick={toggleFullScreen} title="Full screen (F11)">
          ⛶
        </button>
        <span className="spacer" />
        <div className="search">
          <input
            ref={searchRef}
            type="search"
            placeholder="Search (Ctrl+F)"
            aria-label="Search in document"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onSearchKey}
          />
          <label className="match-case" title="Match upper and lower case">
            <input type="checkbox" checked={matchCase} onChange={(e) => setMatchCase(e.target.checked)} />
            Aa
          </label>
          <button onClick={() => search(true, true)} disabled={!query} title="Previous match (Shift+Enter)">
            ‹
          </button>
          <button onClick={() => search(true)} disabled={!query} title="Next match (Enter)">
            ›
          </button>
          {query && matches && (
            <span className="muted match-count">
              {matches.total ? `${matches.current} of ${matches.total}` : "No matches"}
            </span>
          )}
        </div>
      </div>

      <div className="viewer-body">
        {sidebar && pdf && (
          <aside className="sidebar">
            <div className="sidebar-tabs" role="tablist">
              <button role="tab" aria-selected={sidebar === "pages"} onClick={() => setSidebar("pages")}>
                Pages
              </button>
              <button
                role="tab"
                aria-selected={sidebar === "bookmarks"}
                onClick={() => setSidebar("bookmarks")}
                disabled={!hasOutline}
                title={hasOutline ? "" : "This file has no bookmarks"}
              >
                Bookmarks
              </button>
            </div>
            {sidebar === "pages" ? (
              <Thumbnails pdf={pdf} current={page} rotation={rotation} onSelect={goTo} />
            ) : (
              <Bookmarks pdf={pdf} onSelect={(dest) => parts.current?.link.goToDestination(dest)} />
            )}
          </aside>
        )}
        <div className="viewer-main">
          {error && <p className="notice error-notice viewer-error">This file could not be shown: {error}</p>}
          <div className="viewer-scroll" ref={containerRef} tabIndex={0}>
            <div className="pdfViewer" ref={viewerRef} />
          </div>
        </div>
      </div>
    </div>
  );
}
