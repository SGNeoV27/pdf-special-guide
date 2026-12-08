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

/// PDF files named on the command line, e.g. from "Open with" in Explorer.
#[tauri::command]
fn startup_files() -> Vec<String> {
    std::env::args()
        .skip(1)
        .filter(|a| a.to_lowercase().ends_with(".pdf") && std::path::Path::new(a).is_file())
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
        .setup(|app| {
            let engine = Engine::start(app.handle())?;
            app.manage(engine);
            if std::env::args().any(|a| a == "--self-test") {
                self_test(app.handle().clone());
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![engine_request, startup_files])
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
