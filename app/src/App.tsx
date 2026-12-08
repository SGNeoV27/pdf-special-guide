import { useCallback, useEffect, useRef, useState } from "react";
import { ask, message as showMessage, open, save } from "@tauri-apps/plugin-dialog";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import {
  EngineVersion,
  RecentFile,
  clearRecent,
  closeDocument,
  engineVersion,
  openDocument,
  recentFiles,
  removeRecent,
  request,
  saveDocument,
} from "./engine";
import { Menu, Menubar } from "./Menubar";
import { AboutDialog, PropertiesDialog, ShortcutsDialog } from "./Dialogs";
import { sendViewerCommand } from "./viewerCommands";
import { ConvertDialog } from "./ConvertDialog";
import { ConvertMethod, convertOptions } from "./engine";

type Theme = "system" | "light" | "dark";
type DialogName = "about" | "shortcuts" | "properties" | "convert" | null;

function applyTheme(theme: Theme) {
  const dark = theme === "dark" || (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}
import { Tab, TabsState, addTab, closeTab, copyName, emptyTabs, moveTab, tabKey, updateTab } from "./tabs";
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
  const [message, setMessage] = useState<string | null>(null);
  const [theme, setTheme] = useState<Theme>("system");
  const [dialog, setDialog] = useState<DialogName>(null);
  const [convertMethods, setConvertMethods] = useState<ConvertMethod[]>(["pdf2docx"]);

  // Follow the chosen theme, and Windows' own setting when "system" is chosen.
  useEffect(() => {
    applyTheme(theme);
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const follow = () => applyTheme(theme);
    media.addEventListener("change", follow);
    return () => media.removeEventListener("change", follow);
  }, [theme]);

  function chooseTheme(t: Theme) {
    setTheme(t);
    void request("settings.set", { values: { theme: t } });
  }

  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => setMessage(null), 6000);
    return () => clearTimeout(timer);
  }, [message]);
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
        convertOptions().then(setConvertMethods).catch(() => undefined);
        request<{ theme: Theme }>("settings.get").then((st) => setTheme(st.theme)).catch(() => undefined);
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

  /**
   * Save As: the user picks a name. Windows asks before replacing another file;
   * replacing the file this document came from is asked here as well.
   */
  async function saveAs(tab: Tab) {
    const docId = tab.info?.doc_id;
    if (!docId) return;
    const target = await save({
      defaultPath: copyName(tab.path),
      filters: [{ name: "PDF files", extensions: ["pdf"] }],
    });
    if (!target) return;
    try {
      let saved;
      try {
        saved = await saveDocument(docId, target);
      } catch (e) {
        if ((e as { code?: string }).code !== "exists") throw e;
        if (tabKey(target) === tab.key || tabKey(target + ".pdf") === tab.key) {
          const replace = await ask(`Replace the original file ${tab.name}?`, {
            title: "Replace original",
            kind: "warning",
            okLabel: "Replace",
            cancelLabel: "Cancel",
          });
          if (!replace) return;
        }
        saved = await saveDocument(docId, target, true);
      }
      setTabs((s) => moveTab(s, tab.key, saved.path));
      setMessage(`Saved as ${saved.name}`);
      refreshRecent();
    } catch (e) {
      setMessage(null);
      await showMessage((e as Error).message, { title: "Not saved", kind: "error" });
    }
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
      if (key === "s" && e.shiftKey && s.active) {
        e.preventDefault();
        const tab = s.tabs.find((t) => t.key === s.active);
        if (tab) void saveAs(tab);
      } else if (key === "o") {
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
  const viewing = !!activeTab?.info?.doc_id;
  const view = (label: string, cmd: Parameters<typeof sendViewerCommand>[0], shortcut?: string) => ({
    label,
    shortcut,
    disabled: !viewing,
    run: () => sendViewerCommand(cmd),
  });

  const menus: Menu[] = [
    {
      label: "File",
      items: [
        { label: "Open…", shortcut: "Ctrl+O", disabled: !ready, run: () => void pickFiles() },
        { label: "Save As…", shortcut: "Ctrl+Shift+S", disabled: !viewing, run: () => activeTab && void saveAs(activeTab) },
        { label: "Convert to Word…", disabled: !viewing, run: () => setDialog("convert") },
        "separator",
        { label: "Close tab", shortcut: "Ctrl+W", disabled: !activeTab, run: () => activeTab && void close(activeTab) },
        {
          label: "Close all tabs",
          disabled: tabs.tabs.length === 0,
          run: () => tabs.tabs.forEach((t) => void close(t)),
        },
        ...(recent.length
          ? (["separator", ...recent.slice(0, 6).map((f) => ({
              label: f.name,
              disabled: !f.exists || !ready,
              run: () => openPaths([f.path]),
            }))] as Menu["items"])
          : []),
        "separator",
        { label: "Exit", shortcut: "Alt+F4", run: () => void getCurrentWindow().close() },
      ],
    },
    {
      label: "Edit",
      items: [
        view("Copy", "copy", "Ctrl+C"),
        view("Select all text", "select-all", "Ctrl+A"),
        "separator",
        view("Find…", "find", "Ctrl+F"),
      ],
    },
    {
      label: "View",
      items: [
        view("Zoom in", "zoom-in", "Ctrl++"),
        view("Zoom out", "zoom-out", "Ctrl+-"),
        view("Fit width", "fit-width", "Ctrl+0"),
        view("Fit page", "fit-page"),
        view("Actual size", "actual-size"),
        "separator",
        view("Turn view left", "rotate-left"),
        view("Turn view right", "rotate-right"),
        "separator",
        view("Continuous", "layout-continuous"),
        view("Single page", "layout-single"),
        view("Two pages", "layout-two"),
        "separator",
        view("Side panel", "toggle-sidebar"),
        {
          label: "Full screen",
          shortcut: "F11",
          run: async () => {
            const win = getCurrentWindow();
            await win.setFullscreen(!(await win.isFullscreen()));
          },
        },
      ],
    },
    {
      label: "Document",
      items: [
        view("First page", "first-page", "Home"),
        view("Last page", "last-page", "End"),
        "separator",
        { label: "Properties…", disabled: !viewing, run: () => setDialog("properties") },
      ],
    },
    {
      label: "Tools",
      items: [{ label: "Convert to Word…", disabled: !viewing, run: () => setDialog("convert") }],
    },
    {
      label: "Security",
      items: [{ label: "Security details…", disabled: !viewing, run: () => setDialog("properties") }],
    },
    {
      label: "Settings",
      items: [
        { label: "Theme: same as Windows", checked: theme === "system", run: () => chooseTheme("system") },
        { label: "Theme: light", checked: theme === "light", run: () => chooseTheme("light") },
        { label: "Theme: dark", checked: theme === "dark", run: () => chooseTheme("dark") },
      ],
    },
    {
      label: "Help",
      items: [
        { label: "Keyboard shortcuts", run: () => setDialog("shortcuts") },
        { label: "About Footes PDF Editor", run: () => setDialog("about") },
      ],
    },
  ];

  return (
    <div className="app">
      <header className="topbar">
        <Menubar menus={menus} />
        <span className="brand">Footes PDF Editor</span>
        <button onClick={pickFiles} disabled={!ready} title="Open (Ctrl+O)">
          Open…
        </button>
        <button
          onClick={() => activeTab && saveAs(activeTab)}
          disabled={!activeTab?.info?.doc_id}
          title="Save a copy under a new name (Ctrl+Shift+S)"
        >
          Save As…
        </button>
        <button onClick={() => setDialog("convert")} disabled={!viewing} title="Make an editable Word file from this PDF">
          Convert to Word…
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
      {dialog === "about" && (
        <AboutDialog version={engine.kind === "ready" ? engine.version : null} onClose={() => setDialog(null)} />
      )}
      {dialog === "convert" && activeTab?.info?.doc_id && (
        <ConvertDialog tab={activeTab} methods={convertMethods} onClose={() => setDialog(null)} />
      )}
      {dialog === "shortcuts" && <ShortcutsDialog onClose={() => setDialog(null)} />}
      {dialog === "properties" && activeTab?.info && (
        <PropertiesDialog info={activeTab.info} onClose={() => setDialog(null)} />
      )}

      <footer className="status">
        {engine.kind === "starting" && "Starting document engine…"}
        {engine.kind === "ready" && message && <span className="status-message">{message} · </span>}
        {engine.kind === "ready" &&
          (activeTab?.info?.page_count
            ? `${activeTab.info.page_count} pages`
            : `Engine ${engine.version.engine} ready · PyMuPDF ${engine.version.pymupdf}`)}
        {engine.kind === "failed" && <span className="error">Document engine failed to start: {engine.message}</span>}
      </footer>
    </div>
  );
}
