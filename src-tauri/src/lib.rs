use std::sync::Mutex;
use tauri::Manager;
use tauri_plugin_shell::process::CommandChild;
use tauri_plugin_shell::ShellExt;

struct BackendState(Mutex<Option<CommandChild>>);

#[tauri::command]
async fn start_backend(app: tauri::AppHandle, mock: bool) -> Result<(), String> {
    let state = app.state::<BackendState>();
    let mut guard = state.0.lock().unwrap();

    if guard.is_some() {
        return Ok(());
    }

    let mut args: Vec<&str> = vec![];
    if mock {
        args.push("--mock");
    }

    let (mut rx, child) = app
        .shell()
        .sidecar("gamma-backend")
        .map_err(|e| e.to_string())?
        .args(&args)
        .spawn()
        .map_err(|e| e.to_string())?;

    *guard = Some(child);

    tauri::async_runtime::spawn(async move {
        use tauri_plugin_shell::process::CommandEvent;
        while let Some(event) = rx.recv().await {
            match event {
                CommandEvent::Stdout(line) => {
                    eprintln!("[backend] {}", String::from_utf8_lossy(&line));
                }
                CommandEvent::Stderr(line) => {
                    eprintln!("[backend stderr] {}", String::from_utf8_lossy(&line));
                }
                CommandEvent::Terminated(_) => {
                    eprintln!("[backend] process terminated");
                    break;
                }
                _ => {}
            }
        }
    });

    Ok(())
}

#[tauri::command]
async fn stop_backend(app: tauri::AppHandle) -> Result<(), String> {
    let state = app.state::<BackendState>();
    let mut guard = state.0.lock().unwrap();
    if let Some(child) = guard.take() {
        child.kill().map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .manage(BackendState(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![start_backend, stop_backend])
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { .. } = event {
                let app = window.app_handle().clone();
                // Extract the child inside a block so state/guard are dropped before kill()
                let child = {
                    let state = app.state::<BackendState>();
                    state.0.lock().ok().and_then(|mut g| g.take())
                };
                if let Some(c) = child {
                    let _ = c.kill();
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
