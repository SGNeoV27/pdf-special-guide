import { useEffect, useState } from "react";
import { save } from "@tauri-apps/plugin-dialog";
import { openPath, revealItemInDir } from "@tauri-apps/plugin-opener";
import { ConvertMethod, JobStatus, cancelJob, docxName, jobStatus, startConvert } from "./engine";
import type { Tab } from "./tabs";

type Stage =
  | { kind: "choose" }
  | { kind: "running"; job: JobStatus }
  | { kind: "done"; job: JobStatus }
  | { kind: "failed"; message: string }
  | { kind: "cancelled" };

/** Convert the open document to a Word file: choose, watch progress, open the result. */
export function ConvertDialog({ tab, methods, onClose }: { tab: Tab; methods: ConvertMethod[]; onClose: () => void }) {
  const [method, setMethod] = useState<ConvertMethod>("pdf2docx");
  const [stage, setStage] = useState<Stage>({ kind: "choose" });

  // Ask the engine how the job is going, a few times a second.
  const jobId = stage.kind === "running" ? stage.job.job_id : null;
  useEffect(() => {
    if (!jobId) return;
    const timer = setInterval(async () => {
      try {
        const job = await jobStatus(jobId);
        if (job.state === "running") setStage({ kind: "running", job });
        else if (job.state === "done") setStage({ kind: "done", job });
        else if (job.state === "cancelled") setStage({ kind: "cancelled" });
        else setStage({ kind: "failed", message: job.error ?? "The conversion failed." });
      } catch (e) {
        setStage({ kind: "failed", message: (e as Error).message });
      }
    }, 400);
    return () => clearInterval(timer);
  }, [jobId]);

  async function start() {
    const docId = tab.info?.doc_id;
    if (!docId) return;
    const target = await save({
      defaultPath: docxName(tab.path),
      filters: [{ name: "Word document", extensions: ["docx"] }],
    });
    if (!target) return; // Windows has already asked before replacing an existing file
    try {
      setStage({ kind: "running", job: await startConvert(docId, target, method) });
    } catch (e) {
      setStage({ kind: "failed", message: (e as Error).message });
    }
  }

  const running = stage.kind === "running";
  function close() {
    if (stage.kind === "running") void cancelJob(stage.job.job_id);
    onClose();
  }

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape" && !running) onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [running, onClose]);

  return (
    <div className="dialog-backdrop">
      <div className="dialog convert" role="dialog" aria-modal="true" aria-label="Convert to Word">
        <h2>Convert to Word</h2>

        {stage.kind === "choose" && (
          <>
            <p>
              Makes an editable Word file from <strong>{tab.name}</strong>. The PDF is not changed.
            </p>
            {tab.info?.scanned && (
              <p className="notice">
                This PDF is a scan (pictures of pages, no real text). The Word file will hold the page pictures, so
                its text can't be edited. Text recognition (OCR) comes in a later version.
              </p>
            )}
            <fieldset className="choices">
              <legend>Converter</legend>
              <label>
                <input type="radio" checked={method === "pdf2docx"} onChange={() => setMethod("pdf2docx")} />
                <span>
                  <strong>Footes converter</strong> (recommended)
                  <br />
                  <small>Keeps tables, fonts and links. Works without Microsoft Word.</small>
                </span>
              </label>
              {methods.includes("word") && (
                <label>
                  <input type="radio" checked={method === "word"} onChange={() => setMethod("word")} />
                  <span>
                    <strong>Microsoft Word</strong>
                    <br />
                    <small>Uses your own copy of Word. Word may show a one-off notice: click OK.</small>
                  </span>
                </label>
              )}
            </fieldset>
            <div className="dialog-actions">
              <button onClick={onClose}>Cancel</button>
              <button className="primary" autoFocus onClick={start}>
                Choose where to save…
              </button>
            </div>
          </>
        )}

        {running && (
          <>
            <progress value={stage.job.progress} max={1} />
            <p className="muted">
              {stage.job.message} · {Math.round(stage.job.progress * 100)}%
            </p>
            <div className="dialog-actions">
              <button onClick={close}>Cancel conversion</button>
            </div>
          </>
        )}

        {stage.kind === "done" && (
          <>
            <p>
              Saved as <strong>{stage.job.result.path?.split(/[\\/]/).pop()}</strong>.
            </p>
            {stage.job.result.fonts_changed && Object.keys(stage.job.result.fonts_changed).length > 0 && (
              <p className="muted">
                Fonts not on this PC were swapped for ones with the same letter widths:{" "}
                {Object.entries(stage.job.result.fonts_changed)
                  .map(([a, b]) => `${a} → ${b}`)
                  .join(", ")}
                .
              </p>
            )}
            <div className="dialog-actions">
              <button onClick={() => stage.job.result.path && void revealItemInDir(stage.job.result.path)}>
                Show in folder
              </button>
              <button onClick={onClose}>Close</button>
              <button
                className="primary"
                autoFocus
                onClick={() => {
                  if (stage.job.result.path) void openPath(stage.job.result.path);
                  onClose();
                }}
              >
                Open in Word
              </button>
            </div>
          </>
        )}

        {stage.kind === "failed" && (
          <>
            <p className="notice error-notice">The conversion did not finish: {stage.message}</p>
            <div className="dialog-actions">
              <button onClick={() => setStage({ kind: "choose" })}>Try again</button>
              <button autoFocus onClick={onClose}>
                Close
              </button>
            </div>
          </>
        )}

        {stage.kind === "cancelled" && (
          <>
            <p>Cancelled. No Word file was saved.</p>
            <div className="dialog-actions">
              <button autoFocus onClick={onClose}>
                Close
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
