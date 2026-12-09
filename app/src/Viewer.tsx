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
import {
  EditState,
  deletePages,
  extractPages,
  insertBlankPage,
  insertFilePages,
  movePages,
  rotatePages,
} from "./engine";
import { ask, message as showMessage, open as openDialog, save as saveDialog } from "@tauri-apps/plugin-dialog";
import { LineEditor, LineTarget, useEditClicks } from "./LineEditor";
import { PicturePlacer, PictureTool } from "./ImagePlacer";
import { TextPlacer } from "./TextPlacer";

type ViewMode = "continuous" | "single" | "two";
type SidebarTab = "pages" | "bookmarks";

interface Props {
  docId: string;
  password?: string;
  active: boolean;
  /** Goes up by one after each change to the document, to show it again. */
  revision: number;
  /** Why the text can't be edited, or null when it can. */
  editBlocked: string | null;
  /** Why nothing in the file may be changed (its security settings), or null. Scans can still be
   *  added to, rotated and reordered even though their text can't be edited. */
  changeBlocked: string | null;
  onEdited: (state: EditState) => void;
}

/** One document's pages, toolbar and side panel. Text can be selected, copied and searched. */
export function Viewer({ docId, password, active, revision, editBlocked, changeBlocked, onEdited }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const parts = useRef<{ viewer: PDFViewer; link: PDFLinkService; bus: EventBus } | null>(null);
  const restoreRef = useRef<{ scale: string; top: number; left: number } | null>(null);
  const pdfRef = useRef<PDFDocumentProxy | null>(null);
  const taskRef = useRef<ReturnType<typeof pdfjsLib.getDocument> | null>(null);

  const [pdf, setPdfState] = useState<PDFDocumentProxy | null>(null);
  const setPdf = (fn: (old: PDFDocumentProxy | null) => PDFDocumentProxy) =>
    setPdfState((old) => {
      const next = fn(old);
      pdfRef.current = next;
      return next;
    });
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
  const [editMode, setEditMode] = useState(false);
  const [target, setTarget] = useState<LineTarget | null>(null);
  const [editNote, setEditNote] = useState<string | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [menuAt, setMenuAt] = useState<{ x: number; y: number } | null>(null);
  const [placing, setPlacing] = useState<PictureTool | null>(null);
  const [adding, setAdding] = useState(false);
  const [placeNote, setPlaceNote] = useState<string | null>(null);

  /** Choose a picture, then let the user put it on a page. */
  async function startImage() {
    if (changeBlocked) return;
    const path = await openDialog({
      multiple: false,
      title: "Choose a picture or signature",
      filters: [{ name: "Pictures", extensions: ["png", "jpg", "jpeg", "bmp", "gif", "tif", "tiff"] }],
    });
    if (typeof path !== "string") return;
    setEditMode(false);
    setTarget(null);
    setPlaceNote(null);
    setAdding(false);
    setPlacing({ mode: "insert", path, name: path.split(/[\\/]/).pop() ?? "Picture" });
  }

  function startAddText() {
    if (changeBlocked) return;
    setEditMode(false);
    setTarget(null);
    setPlacing(null);
    setPlaceNote(null);
    setAdding(true);
  }

  function startMove() {
    if (changeBlocked) return;
    setAdding(false);
    setEditMode(false);
    setTarget(null);
    setPlaceNote(null);
    setPlacing({ mode: "move" });
  }

  useEditClicks({
    enabled: editMode && !editBlocked,
    docId,
    containerRef,
    parts,
    onTarget: (t) => {
      setEditNote(null);
      setTarget(t);
    },
    onNote: setEditNote,
  });
  // A reload redraws the pages: the edit box goes with the old drawing.
  useEffect(() => setTarget(null), [revision]);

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
      const keep = restoreRef.current;
      viewer.currentScaleValue = keep?.scale ?? "page-width";
      if (keep) {
        container.scrollTop = keep.top;
        container.scrollLeft = keep.left;
      }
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

    return () => {
      parts.current = null;
      viewer.setDocument(null as unknown as PDFDocumentProxy);
    };
  }, [docId]);

  // Load the document, and load it again after each edit, keeping the place on the page.
  useEffect(() => {
    const p = parts.current;
    if (!p) return;
    const container = containerRef.current!;
    const keep = p.viewer.pagesCount
      ? { scale: p.viewer.currentScaleValue, top: container.scrollTop, left: container.scrollLeft }
      : null;
    restoreRef.current = keep;
    let cancelled = false;
    let task: ReturnType<typeof pdfjsLib.getDocument> | null = null;
    (async () => {
      try {
        const bytes = await invoke<ArrayBuffer>("document_bytes", { docId });
        if (cancelled) return;
        task = pdfjsLib.getDocument({ data: new Uint8Array(bytes), password, ...PDFJS_ASSETS });
        const doc = await task.promise;
        if (cancelled) return;
        p.viewer.setDocument(doc);
        p.link.setDocument(doc);
        // Free the previous copy of the document once the new one is showing.
        const previous = taskRef.current;
        taskRef.current = task;
        void previous?.destroy();
        setPdf(() => doc);
        setError(null);
        const outline = await doc.getOutline();
        if (!cancelled) setHasOutline(!!outline && outline.length > 0);
      } catch (e) {
        if (!cancelled) setError((e as { message?: string }).message ?? String(e));
      }
    })();
    return () => {
      cancelled = true;
      if (task && task !== taskRef.current) void task.destroy();
    };
  }, [docId, password, revision]);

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

  // ---- page organisation (the chosen pages, or the page on screen)
  const chosen = () => (selected.length ? [...selected].sort((a, b) => a - b) : [page - 1]);

  async function pageChange(run: () => Promise<EditState & { first?: number; count?: number }>, count?: number) {
    setMenuAt(null);
    try {
      const r = await run();
      onEdited(r);
      if (r.first !== undefined) {
        const n = r.count ?? count ?? 1;
        setSelected(Array.from({ length: n }, (_, i) => r.first! + i));
      } else {
        setSelected((s) => s.filter((p) => p < r.page_count));
      }
    } catch (e) {
      await showMessage((e as Error).message, { title: "Pages not changed", kind: "error" });
    }
  }

  const pageActions = {
    rotate: (angle: 90 | -90) => pageChange(() => rotatePages(docId, chosen(), angle)),
    remove: async () => {
      const pages = chosen();
      const label = pages.length === 1 ? `page ${pages[0] + 1}` : `${pages.length} pages`;
      if (await ask(`Delete ${label}? You can undo this with Ctrl+Z.`, { title: "Delete pages", kind: "warning", okLabel: "Delete", cancelLabel: "Cancel" })) {
        setSelected([]);
        await pageChange(() => deletePages(docId, pages));
      }
    },
    move: (pages: number[], to: number) => pageChange(() => movePages(docId, pages, to), pages.length),
    blank: () => pageChange(() => insertBlankPage(docId, Math.max(...chosen()) + 1)),
    fromFile: async () => {
      const path = await openDialog({ multiple: false, filters: [{ name: "PDF files", extensions: ["pdf"] }] });
      if (typeof path === "string") await pageChange(() => insertFilePages(docId, path, Math.max(...chosen()) + 1));
    },
    extract: async () => {
      setMenuAt(null);
      const pages = chosen();
      const path = await saveDialog({ filters: [{ name: "PDF files", extensions: ["pdf"] }], defaultPath: "Pages.pdf" });
      if (!path) return;
      try {
        const r = await extractPages(docId, pages, path);
        setEditNote(`Saved ${r.pages} page${r.pages === 1 ? "" : "s"} as ${r.name}.`);
      } catch (e) {
        await showMessage((e as Error).message, { title: "Not saved", kind: "error" });
      }
    },
  };
  const canChangePages = !changeBlocked;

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
        case "edit-mode":
          if (!editBlocked) {
            setPlacing(null);
            setAdding(false);
            setEditMode((m) => !m);
          }
          return;
        case "insert-image":
          return void startImage();
        case "move-image":
          return startMove();
        case "add-text":
          return startAddText();
      }
      if (!canChangePages) return;
      switch (cmd) {
        case "pages-rotate-left": return void pageActions.rotate(-90);
        case "pages-rotate-right": return void pageActions.rotate(90);
        case "pages-delete": return void pageActions.remove();
        case "pages-insert-blank": return void pageActions.blank();
        case "pages-insert-file": return void pageActions.fromFile();
        case "pages-extract": return void pageActions.extract();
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
        <button
          className={editMode ? "on" : ""}
          onClick={() => {
            setEditMode(!editMode);
            setTarget(null);
            setEditNote(null);
          }}
          disabled={!!editBlocked}
          title={editBlocked ?? "Edit text: click a paragraph to change it"}
        >
          ✎ Edit text
        </button>
        <button
          className={adding ? "on" : ""}
          onClick={() => (adding ? setAdding(false) : startAddText())}
          disabled={!!changeBlocked}
          title={changeBlocked ?? "Add new text anywhere on the page"}
        >
          T Add text
        </button>
        <button
          className={placing?.mode === "insert" ? "on" : ""}
          onClick={() => (placing?.mode === "insert" ? setPlacing(null) : void startImage())}
          disabled={!!changeBlocked}
          title={changeBlocked ?? "Insert a picture, such as a signature"}
        >
          ✍ Insert image
        </button>
        <button
          className={placing?.mode === "move" ? "on" : ""}
          onClick={() => (placing?.mode === "move" ? setPlacing(null) : startMove())}
          disabled={!!changeBlocked}
          title={changeBlocked ?? "Move a picture or some text, or resize a picture"}
        >
          ⤡ Move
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

      {menuAt && (
        <PageMenu
          at={menuAt}
          count={chosen().length}
          onClose={() => setMenuAt(null)}
          items={[
            ["Turn left", () => pageActions.rotate(-90)],
            ["Turn right", () => pageActions.rotate(90)],
            ["Insert blank page after", pageActions.blank],
            ["Insert pages from a file after…", pageActions.fromFile],
            ["Save as a new PDF…", pageActions.extract],
            ["Delete", pageActions.remove],
          ]}
        />
      )}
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
              <>
                {canChangePages && (
                  <div className="pages-bar" role="toolbar" aria-label="Pages">
                    <button onClick={() => pageActions.rotate(-90)} title="Turn chosen pages left">⟲</button>
                    <button onClick={() => pageActions.rotate(90)} title="Turn chosen pages right">⟳</button>
                    <button onClick={pageActions.blank} title="Insert a blank page after">＋</button>
                    <button onClick={pageActions.remove} title="Delete chosen pages (Delete)">🗑</button>
                  </div>
                )}
                <div
                  className="thumbs-wrap"
                  onKeyDown={(e) => {
                    if (e.key === "Delete" && canChangePages) {
                      e.preventDefault();
                      void pageActions.remove();
                    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
                      e.preventDefault();
                      setSelected(Array.from({ length: pageCount }, (_, i) => i));
                    }
                  }}
                >
                  <Thumbnails
                    pdf={pdf}
                    current={page}
                    rotation={rotation}
                    selected={selected}
                    onSelect={setSelected}
                    onGo={goTo}
                    onMove={canChangePages ? pageActions.move : undefined}
                    onContextMenu={canChangePages ? (e) => setMenuAt({ x: e.clientX, y: e.clientY }) : undefined}
                  />
                </div>
                {selected.length > 1 && <p className="muted pad small">{selected.length} pages chosen</p>}
              </>
            ) : (
              <Bookmarks pdf={pdf} onSelect={(dest) => parts.current?.link.goToDestination(dest)} />
            )}
          </aside>
        )}
        <div className="viewer-main">
          {error && <p className="notice error-notice viewer-error">This file could not be shown: {error}</p>}
          {editMode && (
            <p className="edit-hint">
              {editNote ?? "Click a paragraph to change it. Ctrl+Enter puts the change on the page, Esc cancels."}
            </p>
          )}
          {adding && (
            <TextPlacer
              docId={docId}
              containerRef={containerRef}
              parts={parts}
              onDone={(state, note) => {
                setAdding(false);
                setPlaceNote(note);
                onEdited(state);
              }}
              onCancel={() => setAdding(false)}
            />
          )}
          {placing && (
            <PicturePlacer
              docId={docId}
              tool={placing}
              containerRef={containerRef}
              parts={parts}
              onDone={(state, note) => {
                setPlacing(null);
                setPlaceNote(note);
                onEdited(state);
              }}
              onCancel={() => setPlacing(null)}
            />
          )}
          {!placing && !adding && !editMode && placeNote && <p className="edit-hint" onClick={() => setPlaceNote(null)}>{placeNote}</p>}
          <div
            className={`viewer-scroll ${editMode ? "editing" : ""} ${placing || adding ? "placing" : ""}`}
            ref={containerRef}
            tabIndex={0}
          >
            <div className="pdfViewer" ref={viewerRef} />
            {target && (
              <LineEditor
                docId={docId}
                target={target}
                onDone={(state, note) => {
                  setTarget(null);
                  setEditNote(note);
                  if (state) onEdited(state);
                }}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

/** Right-click menu for thumbnails. */
function PageMenu({
  at,
  count,
  items,
  onClose,
}: {
  at: { x: number; y: number };
  count: number;
  items: [string, () => void][];
  onClose: () => void;
}) {
  useEffect(() => {
    const close = () => onClose();
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", close);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", close);
    };
  }, [onClose]);
  return (
    <ul className="menu-list context-menu" role="menu" style={{ left: at.x, top: at.y }}>
      <li className="menu-heading">{count === 1 ? "1 page" : `${count} pages`}</li>
      {items.map(([label, run]) => (
        <li
          key={label}
          role="menuitem"
          className="menu-item"
          onMouseDown={(e) => {
            e.stopPropagation();
            onClose();
            run();
          }}
        >
          <span />
          <span className="menu-label">{label}</span>
          <span />
        </li>
      ))}
    </ul>
  );
}
