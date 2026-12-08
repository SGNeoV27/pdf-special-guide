import { useEffect, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { DocumentInfo, EngineVersion, documentInfo, engineVersion, formatSize } from "./engine";

type EngineState =
  | { kind: "starting" }
  | { kind: "ready"; version: EngineVersion }
  | { kind: "failed"; message: string };

export default function App() {
  const [engine, setEngine] = useState<EngineState>({ kind: "starting" });
  const [doc, setDoc] = useState<DocumentInfo | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    engineVersion()
      .then((version) => setEngine({ kind: "ready", version }))
      .catch((e: Error) => setEngine({ kind: "failed", message: e.message }));
  }, []);

  async function openPdf() {
    setError(null);
    const path = await open({ multiple: false, filters: [{ name: "PDF", extensions: ["pdf"] }] });
    if (typeof path !== "string") return;
    try {
      setDoc(await documentInfo(path));
    } catch (e) {
      setDoc(null);
      setError((e as Error).message);
    }
  }

  return (
    <div className="app">
      <header className="toolbar">
        <span className="brand">Footes PDF Editor</span>
        <button onClick={openPdf} disabled={engine.kind !== "ready"}>
          Open PDF…
        </button>
      </header>

      <main className="content">
        {error && <p className="error">{error}</p>}
        {doc ? (
          <dl className="facts">
            <dt>File</dt>
            <dd>{doc.name}</dd>
            <dt>Size</dt>
            <dd>{formatSize(doc.size_bytes)}</dd>
            {doc.needs_password ? (
              <>
                <dt>Status</dt>
                <dd>Protected: a password is needed to open it</dd>
              </>
            ) : (
              <>
                <dt>Pages</dt>
                <dd>{doc.page_count}</dd>
                {doc.title && (
                  <>
                    <dt>Title</dt>
                    <dd>{doc.title}</dd>
                  </>
                )}
                <dt>Editing</dt>
                <dd>{doc.can_modify ? "Allowed" : "Not allowed by the file's security settings"}</dd>
              </>
            )}
          </dl>
        ) : (
          !error && <p className="hint">Open a PDF to see its details. Viewing comes next.</p>
        )}
      </main>

      <footer className="status">
        {engine.kind === "starting" && "Starting document engine…"}
        {engine.kind === "ready" &&
          `Engine ${engine.version.engine} ready · PyMuPDF ${engine.version.pymupdf} · Python ${engine.version.python}`}
        {engine.kind === "failed" && <span className="error">Document engine failed to start: {engine.message}</span>}
      </footer>
    </div>
  );
}
