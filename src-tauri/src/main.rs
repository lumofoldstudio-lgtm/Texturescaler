#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend;
mod files;

use std::time::Duration;

use tauri::{Manager, RunEvent, State};

use backend::{Backend, Connection};

/// Länger als der Start-Timeout, damit dessen Fehlermeldung ankommt.
const CONNECTION_TIMEOUT: Duration = Duration::from_secs(60);

#[tauri::command(async)]
fn get_backend_connection(backend: State<'_, Backend>) -> Result<Connection, String> {
    backend.connection(CONNECTION_TIMEOUT)
}

fn main() {
    tauri::Builder::default()
        // Nur für `last_paths.json`, siehe `capabilities/default.json`.
        .plugin(tauri_plugin_fs::init())
        // Dialog und Opener benutzt ausschließlich `files.rs`. Das Webview hat
        // für beide Plugins keine Berechtigung.
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(Backend::default())
        .manage(files::LibraryRoots::default())
        .setup(|app| {
            backend::start(app.handle());
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_backend_connection,
            files::pick_library_folder,
            files::pick_save_path,
            files::confirm_overwrite,
            files::open_image,
            files::reveal_image,
        ])
        .build(tauri::generate_context!())
        .expect("Tauri-App konnte nicht erstellt werden")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                app.state::<Backend>().stop();
            }
        });
}
