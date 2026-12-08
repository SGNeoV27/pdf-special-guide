import { useCallback, useEffect, useRef, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { invoke } from "@tauri-apps/api/core";
import {
  EngineVersion,
  RecentFile,
  clearRecent,
  closeDocument,
  engineVersion,
  openDocument,
  recentFiles,
  removeRecent,
} from "./engine";
import { Tab, TabsState, addTab, closeTab, emptyTabs, tabKey, updateTab } from "./tabs";
import { DocumentPanel } from "./DocumentPanel";
import { StartPage } from "./StartPage";

type EngineState =
  | { kind: "starting" }
  | { kind: "ready"; version: EngineVersion }
  | { kind: "failed"; message: string };

export default function App() {
  const [engine, setEngine] = useState<EngineState>({ kind: "starting" });
  const [tabs, setTabs] = useState<TabsState>(emptyTabs);
  const [recent, setRecent] = useState<RecentFile[]>([]);
  const [dragging, setDragging] = useState(false);
  // The latest tabs, for callbacks that outlive a render (drag and drop).
  const tabsRef = useRef(tabs);
  tabsRef.current = tabs;

  const refreshRecent = useCallback(() => {
    recentFiles().then(setRecent).catch(() => setRecent([]));
  }, []);

  useEffect(() => {
    engineVersion()
      .then((version) => {
        setEngine({ kind: "ready", version });
        refreshRecent();
      })
      .catch((e: Error) => setEngine({ kind: "failed", message: e.message }));
  }, [refreshRecent]);

  // Files passed in when the app was started (Explorer "Open with").
  const startupDone = useRef(false);

  const load = useCallback(
    async (path: string, password?: string) => {
      const key = tabKey(path);
      setTabs((s) => updateTab(s, key, { loading: true, error: undefined }));
      try {
        const info = await openDocument(path, password);
        setTabs((s) =>
          updateTab(s, key, {
            loading: false,
            info,
            locked: info.needs_password,
            name: info.name,
            error: undefined,
            password: info.needs_password ? undefined : password,
          }),
        );
        if (!info.needs_password) refreshRecent();
      } catch (e) {
        const err = e as Error & { code?: string };
        // A wrong password keeps the password box open, with the reason shown.
        setTabs((s) =>
          updateTab(s, key, { loading: false, error: err.message, locked: err.code === "wrong_password" }),
        );
      }
    },
    [refreshRecent],
  );

  const openPaths = useCallback(
    (paths: string[]) => {
      for (const path of paths) {
        const alreadyOpen = tabsRef.current.tabs.some((t) => t.key === tabKey(path));
        setTabs((s) => addTab(s, path));
        if (!alreadyOpen) void load(path);
      }
    },
    [load],
  );

  useEffect(() => {
    if (engine.kind !== "ready" || startupDone.current) return;
    startupDone.current = true;
    invoke<string[]>("startup_files").then((paths) => paths.length && openPaths(paths));
  }, [engine.kind, openPaths]);

  async function pickFiles() {
    const picked = await open({ multiple: true, filters: [{ name: "PDF files", extensions: ["pdf"] }] });
    if (picked) openPaths(Array.isArray(picked) ? picked : [picked]);
  }

  async function close(tab: Tab) {
    setTabs((s) => closeTab(s, tab.key));
    if (tab.info?.doc_id) await closeDocument(tab.info.doc_id).catch(() => undefined);
  }

  // Drag files from Explorer onto the window.
  useEffect(() => {
    let stop: (() => void) | undefined;
    let cancelled = false;
    getCurrentWebview()
      .onDragDropEvent((event) => {
        const p = event.payload;
        if (p.type === "enter" || p.type === "over") setDragging(true);
        else if (p.type === "leave") setDragging(false);
        else if (p.type === "drop") {
          setDragging(false);
          openPaths(p.paths.filter((path) => path.toLowerCase().endsWith(".pdf")));
        }
      })
      .then((unlisten) => (cancelled ? unlisten() : (stop = unlisten)));
    return () => {
      cancelled = true;
      stop?.();
    };
  }, [openPaths]);

  // Ctrl+O opens, Ctrl+W closes the current tab, Ctrl+Tab moves between tabs.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (!e.ctrlKey) return;
      const s = tabsRef.current;
      const key = e.key.toLowerCase();
      if (key === "o") {
        e.preventDefault();
        void pickFiles();
      } else if (key === "w" && s.active) {
        e.preventDefault();
        const tab = s.tabs.find((t) => t.key === s.active);
        if (tab) void close(tab);
      } else if (e.key === "Tab" && s.tabs.length > 1) {
        e.preventDefault();
        const i = s.tabs.findIndex((t) => t.key === s.active);
        const next = (i + (e.shiftKey ? -1 : 1) + s.tabs.length) % s.tabs.length;
        setTabs({ ...s, active: s.tabs[next].key });
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const activeTab = tabs.tabs.find((t) => t.key === tabs.active);
  const ready = engine.kind === "ready";

  return (
    <div className="app">
      <header className="toolbar">
        <span className="brand">Footes PDF Editor</span>
        <button onClick={pickFiles} disabled={!ready} title="Open (Ctrl+O)">
          Open…
        </button>
      </header>

      {tabs.tabs.length > 0 && (
        <nav className="tabs" role="tablist">
          {tabs.tabs.map((tab) => (
            <div
              key={tab.key}
              role="tab"
              aria-selected={tab.key === tabs.active}
              className={`tab ${tab.key === tabs.active ? "active" : ""}`}
              title={tab.path}
              onClick={() => setTabs({ ...tabs, active: tab.key })}
              onAuxClick={(e) => e.button === 1 && void close(tab)}
            >
              <span className="tab-name">
                {tab.locked && "🔒 "}
                {tab.name}
              </span>
              <button
                className="tab-close"
                aria-label={`Close ${tab.name}`}
                title="Close (Ctrl+W)"
                onClick={(e) => {
                  e.stopPropagation();
                  void close(tab);
                }}
              >
                ×
              </button>
            </div>
          ))}
        </nav>
      )}

      <main className={activeTab ? "content has-doc" : "content"}>
        {tabs.tabs.map((tab) => (
          <div key={tab.key} className="tab-panel" hidden={tab.key !== tabs.active}>
            <DocumentPanel tab={tab} active={tab.key === tabs.active} onPassword={(pw) => load(tab.path, pw)} />
          </div>
        ))}
        {!activeTab && (
          <StartPage
            ready={ready}
            recent={recent}
            onOpen={pickFiles}
            onOpenRecent={(path) => openPaths([path])}
            onRemove={(path) => removeRecent(path).then(refreshRecent)}
            onClear={() => clearRecent().then(refreshRecent)}
          />
        )}
      </main>

      {dragging && <div className="drop-overlay">Drop PDF files to open them</div>}

      <footer className="status">
        {engine.kind === "starting" && "Starting document engine…"}
        {engine.kind === "ready" &&
          (activeTab?.info?.page_count
            ? `${activeTab.info.page_count} pages`
            : `Engine ${engine.version.engine} ready · PyMuPDF ${engine.version.pymupdf}`)}
        {engine.kind === "failed" && <span className="error">Document engine failed to start: {engine.message}</span>}
      </footer>
    </div>
  );
}
