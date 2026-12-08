//! Starts the Python document engine beside the app and passes requests to it.
//!
//! Protocol: one JSON object per line. The app sends
//! `{"id": n, "method": "...", "params": {...}}` and the engine answers with
//! `{"id": n, "result": ...}` or `{"id": n, "error": {"code", "message"}}`.

use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde::Serialize;
use serde_json::{json, Value};
use tauri::{AppHandle, Manager};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;
use tokio::sync::{oneshot, watch};

/// How long a single request may take before the interface is told.
/// Long jobs (conversion, OCR) will get their own progress-and-cancel path.
const REQUEST_TIMEOUT: Duration = Duration::from_secs(120);
const START_TIMEOUT: Duration = Duration::from_secs(60);

#[derive(Debug, Serialize)]
pub struct EngineFailure {
    pub code: String,
    pub message: String,
}

impl EngineFailure {
    pub fn new(code: &str, message: impl Into<String>) -> Self {
        Self { code: code.into(), message: message.into() }
    }
}

type Pending = Arc<Mutex<HashMap<u64, oneshot::Sender<Result<Value, EngineFailure>>>>>;

pub struct Engine {
    child: Mutex<Option<CommandChild>>,
    pending: Pending,
    next_id: AtomicU64,
    /// None while starting, Some(Ok) once ready, Some(Err) if it failed or stopped.
    status: watch::Receiver<Option<Result<(), String>>>,
}

impl Engine {
    pub fn start(app: &AppHandle) -> Result<Self, Box<dyn std::error::Error>> {
        let data_dir = app.path().app_data_dir()?;
        std::fs::create_dir_all(&data_dir)?;
        let program = engine_program(app)?;
        let (rx, child) = app
            .shell()
            .command(program)
            .args(["--data-dir".as_ref(), data_dir.as_os_str()])
            .spawn()?;
        let pending: Pending = Arc::new(Mutex::new(HashMap::new()));
        let (status_tx, status_rx) = watch::channel(None);
        tauri::async_runtime::spawn(read_events(rx, pending.clone(), status_tx));
        Ok(Self {
            child: Mutex::new(Some(child)),
            pending,
            next_id: AtomicU64::new(1),
            status: status_rx,
        })
    }

    async fn wait_ready(&self) -> Result<(), EngineFailure> {
        let mut status = self.status.clone();
        let ready = tokio::time::timeout(START_TIMEOUT, status.wait_for(|s| s.is_some())).await;
        match ready {
            Err(_) => Err(EngineFailure::new("engine_start", "The document engine took too long to start.")),
            Ok(Err(_)) => Err(EngineFailure::new("engine_start", "The document engine is not running.")),
            Ok(Ok(s)) => match s.as_ref() {
                Some(Ok(())) => Ok(()),
                Some(Err(msg)) => Err(EngineFailure::new("engine_stopped", msg.clone())),
                None => unreachable!(),
            },
        }
    }

    pub async fn request(&self, method: &str, params: Value) -> Result<Value, EngineFailure> {
        self.wait_ready().await?;
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let (tx, rx) = oneshot::channel();
        self.pending.lock().unwrap().insert(id, tx);

        let mut line = json!({ "id": id, "method": method, "params": params }).to_string();
        line.push('\n');
        let written = match self.child.lock().unwrap().as_mut() {
            Some(child) => child.write(line.as_bytes()).map_err(|e| e.to_string()),
            None => Err("The document engine has stopped.".to_string()),
        };
        if let Err(msg) = written {
            self.pending.lock().unwrap().remove(&id);
            return Err(EngineFailure::new("engine_stopped", msg));
        }

        match tokio::time::timeout(REQUEST_TIMEOUT, rx).await {
            Ok(Ok(reply)) => reply,
            Ok(Err(_)) => Err(EngineFailure::new("engine_stopped", "The document engine stopped unexpectedly.")),
            Err(_) => {
                self.pending.lock().unwrap().remove(&id);
                Err(EngineFailure::new("timeout", "The document engine did not answer in time."))
            }
        }
    }

    /// Ask the engine to finish, then make sure it is gone.
    pub fn stop(&self) {
        if let Some(mut child) = self.child.lock().unwrap().take() {
            let _ = child.write(b"{\"id\":0,\"method\":\"shutdown\"}\n");
            std::thread::sleep(Duration::from_millis(300));
            let _ = child.kill();
        }
    }
}

/// The engine ships as a folder of files next to the app (see engine/build_sidecar.py).
fn engine_program(app: &AppHandle) -> Result<std::path::PathBuf, Box<dyn std::error::Error>> {
    let name = if cfg!(windows) { "engine.exe" } else { "engine" };
    let path = app.path().resource_dir()?.join("engine").join(name);
    if !path.is_file() {
        return Err(format!("The document engine is missing: {}", path.display()).into());
    }
    Ok(path)
}

async fn read_events(
    mut rx: tauri::async_runtime::Receiver<CommandEvent>,
    pending: Pending,
    status: watch::Sender<Option<Result<(), String>>>,
) {
    let mut buffer = Vec::new();
    while let Some(event) = rx.recv().await {
        match event {
            CommandEvent::Stdout(bytes) => {
                // Output may arrive in pieces; only act on whole lines.
                buffer.extend_from_slice(&bytes);
                while let Some(pos) = buffer.iter().position(|&b| b == b'\n') {
                    let line: Vec<u8> = buffer.drain(..=pos).collect();
                    handle_line(&line, &pending, &status);
                }
            }
            CommandEvent::Stderr(bytes) => {
                eprintln!("[engine] {}", String::from_utf8_lossy(&bytes).trim_end());
            }
            CommandEvent::Error(err) => eprintln!("[engine] error: {err}"),
            CommandEvent::Terminated(payload) => {
                let msg = format!("The document engine stopped (exit code {:?}).", payload.code);
                let _ = status.send(Some(Err(msg.clone())));
                for (_, tx) in pending.lock().unwrap().drain() {
                    let _ = tx.send(Err(EngineFailure::new("engine_stopped", msg.clone())));
                }
                break;
            }
            _ => {}
        }
    }
}

fn handle_line(
    line: &[u8],
    pending: &Pending,
    status: &watch::Sender<Option<Result<(), String>>>,
) {
    let text = String::from_utf8_lossy(line);
    let text = text.trim();
    if text.is_empty() {
        return;
    }
    let Ok(msg) = serde_json::from_str::<Value>(text) else {
        eprintln!("[engine] unexpected output: {text}");
        return;
    };
    if msg.get("event").and_then(Value::as_str) == Some("ready") {
        let _ = status.send(Some(Ok(())));
        return;
    }
    let Some(id) = msg.get("id").and_then(Value::as_u64) else { return };
    let Some(tx) = pending.lock().unwrap().remove(&id) else { return };
    let reply = if let Some(err) = msg.get("error") {
        Err(EngineFailure::new(
            err.get("code").and_then(Value::as_str).unwrap_or("engine"),
            err.get("message").and_then(Value::as_str).unwrap_or("Unknown engine error"),
        ))
    } else {
        Ok(msg.get("result").cloned().unwrap_or(Value::Null))
    };
    let _ = tx.send(reply);
}
