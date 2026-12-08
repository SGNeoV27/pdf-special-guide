import { ReactNode, useEffect } from "react";
import { openUrl } from "@tauri-apps/plugin-opener";
import { DocumentInfo, EngineVersion, formatSize } from "./engine";

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog" role="dialog" aria-modal="true" aria-label={title}>
        <h2>{title}</h2>
        {children}
        <div className="dialog-actions">
          <button autoFocus onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

export function PropertiesDialog({ info, onClose }: { info: DocumentInfo; onClose: () => void }) {
  return (
    <Dialog title="Document properties" onClose={onClose}>
      <dl className="facts">
        <dt>File</dt>
        <dd>{info.path}</dd>
        <dt>Size</dt>
        <dd>{formatSize(info.size_bytes)}</dd>
        <dt>Pages</dt>
        <dd>{info.page_count}</dd>
        <dt>Title</dt>
        <dd>{info.title || "—"}</dd>
        <dt>Author</dt>
        <dd>{info.author || "—"}</dd>
        <dt>Made with</dt>
        <dd>{info.producer || "—"}</dd>
      </dl>
      <h3>Security</h3>
      <dl className="facts">
        <dt>Protection</dt>
        <dd>{info.encrypted ? "Encrypted" : "None"}</dd>
        <dt>Editing</dt>
        <dd>{info.can_modify ? "Allowed" : "Not allowed by the file's security settings"}</dd>
        {info.repaired && (
          <>
            <dt>Condition</dt>
            <dd>Damaged; repaired for viewing (the original is unchanged)</dd>
          </>
        )}
      </dl>
    </Dialog>
  );
}

const SHORTCUTS: [string, string][] = [
  ["Ctrl+O", "Open"],
  ["Ctrl+S", "Save changes"],
  ["Ctrl+Z / Ctrl+Y", "Undo / redo"],
  ["Enter / Esc", "Apply / cancel a text change"],
  ["Ctrl+click, Shift+click", "Choose several page thumbnails"],
  ["Delete", "Delete chosen pages (in the thumbnails)"],
  ["Ctrl+Shift+S", "Save As"],
  ["Ctrl+W", "Close tab"],
  ["Ctrl+Tab / Ctrl+Shift+Tab", "Next / previous tab"],
  ["Ctrl+F", "Search"],
  ["Enter / Shift+Enter", "Next / previous match"],
  ["Ctrl+A", "Select all text"],
  ["Ctrl+C", "Copy"],
  ["Ctrl++ / Ctrl+-", "Zoom in / out"],
  ["Ctrl+mouse wheel", "Zoom"],
  ["Ctrl+0", "Fit width"],
  ["Home / End", "First / last page"],
  ["F11", "Full screen"],
  ["Alt or F10", "Menu bar"],
];

export function ShortcutsDialog({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="Keyboard shortcuts" onClose={onClose}>
      <table className="shortcuts">
        <tbody>
          {SHORTCUTS.map(([keys, what]) => (
            <tr key={keys}>
              <td>
                <kbd>{keys}</kbd>
              </td>
              <td>{what}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Dialog>
  );
}

const SOURCE_URL = "https://github.com/SGNeoV27/pdf-special-guide";

export function AboutDialog({ version, onClose }: { version: EngineVersion | null; onClose: () => void }) {
  return (
    <Dialog title="About Footes PDF Editor" onClose={onClose}>
      <p>A free PDF editor that works entirely on this PC. Your documents are never uploaded.</p>
      {version && (
        <dl className="facts">
          <dt>Version</dt>
          <dd>{version.engine}</dd>
          <dt>Document engine</dt>
          <dd>
            PyMuPDF {version.pymupdf} (MuPDF {version.mupdf}), Python {version.python}
          </dd>
        </dl>
      )}
      <p>
        Released under the GNU Affero General Public License v3. You can get the source code, and the licences
        of the components it uses, from{" "}
        <button className="link" onClick={() => void openUrl(SOURCE_URL)}>
          the project's GitHub page
        </button>
        .
      </p>
    </Dialog>
  );
}
