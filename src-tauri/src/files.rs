//! Native Datei-Dialoge und das Öffnen von Bildern.
//!
//! Die Dialoge laufen hier und nicht im Webview. Nur ein Pfad, den der Nutzer
//! selbst bestätigt hat, wird dem Backend freigegeben.

use std::path::{Path, PathBuf};
use std::sync::{Mutex, PoisonError};

use tauri::{AppHandle, State, WebviewWindow};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_opener::OpenerExt;

use crate::backend::{path_text, Backend};

const IMAGE_EXTENSIONS: [&str; 7] = ["png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp"];

/// Bibliotheksordner, die der Nutzer in dieser Sitzung ausgewählt hat.
#[derive(Default)]
pub struct LibraryRoots(Mutex<Vec<PathBuf>>);

impl LibraryRoots {
    fn add(&self, root: &Path) -> Result<(), String> {
        let root = canonical(root)?;
        let mut roots = self.0.lock().unwrap_or_else(PoisonError::into_inner);
        if !roots.contains(&root) {
            roots.push(root);
        }
        Ok(())
    }

    /// Lässt nur Bilddateien aus ausgewählten Ordnern durch.
    fn require_image(&self, path: &Path) -> Result<PathBuf, String> {
        let resolved = canonical(path)?;
        let is_image = resolved
            .extension()
            .and_then(|ext| ext.to_str())
            .is_some_and(|ext| IMAGE_EXTENSIONS.contains(&ext.to_ascii_lowercase().as_str()));
        let roots = self.0.lock().unwrap_or_else(PoisonError::into_inner);
        if is_image && resolved.is_file() && roots.iter().any(|root| resolved.starts_with(root)) {
            Ok(path.to_path_buf())
        } else {
            Err("Nur Bilder aus dem geöffneten Bibliotheksordner lassen sich öffnen.".into())
        }
    }
}

fn canonical(path: &Path) -> Result<PathBuf, String> {
    path.canonicalize()
        .map_err(|e| format!("{} nicht gefunden: {e}", path.display()))
}

#[tauri::command(async)]
pub fn pick_library_folder(
    window: WebviewWindow,
    app: AppHandle,
    backend: State<'_, Backend>,
    roots: State<'_, LibraryRoots>,
) -> Result<Option<String>, String> {
    let dialog = app.dialog().file().set_parent(&window);
    let Some(chosen) = dialog.blocking_pick_folder() else {
        return Ok(None);
    };
    let path = chosen.into_path().map_err(|e| e.to_string())?;
    roots.add(&path)?;
    backend.grant("root", &path)?;
    Ok(Some(path_text(&path)?.to_owned()))
}

#[tauri::command(async)]
pub fn pick_save_path(
    window: WebviewWindow,
    app: AppHandle,
    backend: State<'_, Backend>,
    default_name: String,
) -> Result<Option<String>, String> {
    let dialog = app
        .dialog()
        .file()
        .set_parent(&window)
        .set_file_name(default_name)
        .add_filter("Bild", &IMAGE_EXTENSIONS);
    let Some(chosen) = dialog.blocking_save_file() else {
        return Ok(None);
    };
    let path = chosen.into_path().map_err(|e| e.to_string())?;
    backend.grant("write", &path)?;
    Ok(Some(path_text(&path)?.to_owned()))
}

/// Fragt vor dem Überschreiben nach. Den Text baut Rust selbst, damit der
/// Nutzer immer den tatsächlich betroffenen Pfad sieht.
#[tauri::command(async)]
pub fn confirm_overwrite(
    window: WebviewWindow,
    app: AppHandle,
    backend: State<'_, Backend>,
    path: PathBuf,
) -> Result<bool, String> {
    let message = format!(
        "Diese Datei mit dem bearbeiteten Bild überschreiben?\n\n{}\n\n\
         Das lässt sich nicht rückgängig machen.",
        path_text(&path)?
    );
    let confirmed = app
        .dialog()
        .message(message)
        .title("Originaldatei überschreiben?")
        .kind(MessageDialogKind::Warning)
        .buttons(MessageDialogButtons::OkCancelCustom(
            "Überschreiben".into(),
            "Abbrechen".into(),
        ))
        .parent(&window)
        .blocking_show();
    if confirmed {
        backend.grant("write", &path)?;
    }
    Ok(confirmed)
}

#[tauri::command(async)]
pub fn open_image(
    app: AppHandle,
    roots: State<'_, LibraryRoots>,
    path: PathBuf,
) -> Result<(), String> {
    let path = roots.require_image(&path)?;
    app.opener()
        .open_path(path_text(&path)?, None::<&str>)
        .map_err(|e| e.to_string())
}

#[tauri::command(async)]
pub fn reveal_image(
    app: AppHandle,
    roots: State<'_, LibraryRoots>,
    path: PathBuf,
) -> Result<(), String> {
    let path = roots.require_image(&path)?;
    app.opener()
        .reveal_item_in_dir(path)
        .map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn only_images_inside_chosen_folders_are_accepted() {
        let base = std::env::temp_dir().join(format!("texturescaler-test-{}", std::process::id()));
        let library = base.join("library");
        fs::create_dir_all(&library).unwrap();
        for file in ["library/a.PNG", "library/a.exe", "fremd.png"] {
            fs::write(base.join(file), b"x").unwrap();
        }
        let roots = LibraryRoots::default();
        assert!(roots.require_image(&library.join("a.PNG")).is_err());
        roots.add(&library).unwrap();

        assert!(roots.require_image(&library.join("a.PNG")).is_ok());
        assert!(roots.require_image(&library.join("a.exe")).is_err());
        assert!(roots.require_image(&library.join("fehlt.png")).is_err());
        assert!(roots.require_image(&library.join("../fremd.png")).is_err());
        fs::remove_dir_all(base).unwrap();
    }
}
