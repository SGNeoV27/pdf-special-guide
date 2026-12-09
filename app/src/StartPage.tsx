import type { RecentFile } from "./engine";

interface Props {
  ready: boolean;
  recent: RecentFile[];
  onOpen: () => void;
  onCombine: () => void;
  onOpenRecent: (path: string) => void;
  onRemove: (path: string) => void;
  onClear: () => void;
}

/** Shown when no file is open: open button, drop hint and recent files. */
export function StartPage({ ready, recent, onOpen, onCombine, onOpenRecent, onRemove, onClear }: Props) {
  return (
    <div className="start">
      <button className="primary" onClick={onOpen} disabled={!ready}>
        Open a PDF or picture…
      </button>
      <button onClick={onCombine} disabled={!ready}>
        Combine pictures into one PDF…
      </button>
      <p className="hint">or drag PDFs or pictures onto this window</p>

      {recent.length > 0 && (
        <section className="recent">
          <div className="recent-head">
            <h2>Recent files</h2>
            <button className="link" onClick={onClear}>
              Clear list
            </button>
          </div>
          <ul>
            {recent.map((f) => (
              <li key={f.path} className={f.exists ? "" : "missing"}>
                <button
                  className="recent-open"
                  disabled={!f.exists || !ready}
                  onClick={() => onOpenRecent(f.path)}
                  title={f.exists ? f.path : `${f.path} (moved or deleted)`}
                >
                  <span className="recent-name">{f.name}</span>
                  <span className="recent-path">{f.exists ? f.path : "Moved or deleted"}</span>
                </button>
                <button className="link" aria-label={`Remove ${f.name} from the list`} onClick={() => onRemove(f.path)}>
                  Remove
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
