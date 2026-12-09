mod engine;

use engine::{Engine, EngineFailure};
use tauri::{Manager, RunEvent, State};

/// The interface's only way to reach documents: forward a request to the engine.
#[tauri::command]
async fn engine_request(
    engine: State<'_, Engine>,
    method: String,
    params: serde_json::Value,
) -> Result<serde_json::Value, EngineFailure> {
    engine.request(&method, params).await
}

/// The document as it is now, as raw PDF bytes for the viewer.
/// The engine writes a temporary copy; it is read here and deleted at once.
#[tauri::command]
async fn document_bytes(engine: State<'_, Engine>, doc_id: String) -> Result<tauri::ipc::Response, EngineFailure> {
    let reply = engine.request("document.snapshot", serde_json::json!({ "doc_id": doc_id })).await?;
    let path = reply
        .get("path")
        .and_then(|p| p.as_str())
        .ok_or_else(|| EngineFailure::new("engine", "The engine did not return a file."))?
        .to_string();
    let bytes = std::fs::read(&path);
    let _ = std::fs::remove_file(&path);
    bytes
        .map(tauri::ipc::Response::new)
        .map_err(|e| EngineFailure::new("cannot_read", format!("The viewer copy could not be read ({e}).")))
}

/// PDF files named on the command line, e.g. from "Open with" in Explorer.
#[tauri::command]
fn startup_files() -> Vec<String> {
    std::env::args()
        .skip(1)
        .filter(|a| {
            // PDFs, and pictures (which open as new PDFs).
            let lower = a.to_lowercase();
            const KINDS: [&str; 15] = [
                ".pdf", ".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".jxr",
                ".jp2", ".psd", ".pnm", ".heic",
            ];
            KINDS.iter().any(|k| lower.ends_with(k)) && std::path::Path::new(a).is_file()
        })
        .collect()
}

/// `--self-test`: start the bundled engine, ask it for its version, print the
/// answer and exit. Used by the automated build to prove the installer works.
fn self_test(handle: tauri::AppHandle) {
    tauri::async_runtime::spawn(async move {
        let engine = handle.state::<Engine>();
        let (code, report) = match engine.request("version", serde_json::json!({})).await {
            Ok(version) => (0, format!("SELF-TEST OK {version}")),
            Err(err) => (1, format!("SELF-TEST FAILED {}: {}", err.code, err.message)),
        };
        println!("{report}");
        // Release builds on Windows have no console, so the build can ask for a file.
        if let Ok(path) = std::env::var("FOOTES_SELF_TEST_OUT") {
            let _ = std::fs::write(path, &report);
        }
        engine.stop();
        handle.exit(code);
    });
}

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            let engine = Engine::start(app.handle())?;
            app.manage(engine);
            if std::env::args().any(|a| a == "--self-test") {
                self_test(app.handle().clone());
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![engine_request, startup_files, document_bytes])
        .build(tauri::generate_context!())
        .expect("error while building Footes PDF Editor");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(engine) = handle.try_state::<Engine>() {
                engine.stop();
            }
        }
    });
}
