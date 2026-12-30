//! Verbindung zum Python-Backend: Start, privater Prozesskanal, Beenden.
//!
//! Das Backend wählt Port und Sitzungsschlüssel selbst und meldet beides nach
//! dem Binden einmalig auf stdout: `BACKEND_READY port=<n> session=<token>`.
//! Freigaben aus nativen Dialogen und der Beenden-Wunsch gehen als JSON-Zeilen
//! über stdin. So steht der Schlüssel in keiner Kommandozeile und in keinem
//! Log. Schließt sich stdin, etwa nach einem Absturz der App, beendet sich
//! das Backend selbst.

use std::fs::{self, File};
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{Condvar, Mutex, MutexGuard, PoisonError};
use std::thread;
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::{AppHandle, Manager};

/// Im Dev-Modus startet der Entwickler das Backend selbst:
/// `python -m backend.main --port 8000`.
const DEV_PORT: u16 = 8000;

/// Der erste Start nach der Installation dauert wegen des Virenscanners länger.
const READY_TIMEOUT: Duration = Duration::from_secs(45);
/// So lange darf das Backend nach dem Beenden-Wunsch aufräumen.
const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(3);
const MAX_LOG_BYTES: u64 = 2 * 1024 * 1024;

/// PyInstaller-`onedir`-Bundle, ausgeliefert über `bundle.resources`.
const SIDECAR_RELATIVE: &str = "binaries/texturescaler-backend/texturescaler-backend.exe";

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Connection {
    pub port: u16,
    /// `None` nur im Dev-Modus.
    pub session: Option<String>,
}

struct Sidecar {
    child: Child,
    stdin: ChildStdin,
}

#[derive(Default)]
pub struct Backend {
    connection: Mutex<Option<Result<Connection, String>>>,
    connected: Condvar,
    sidecar: Mutex<Option<Sidecar>>,
}

/// Ein Panic in einem anderen Thread soll das Aufräumen nicht verhindern.
fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

impl Backend {
    fn set_connection(&self, result: Result<Connection, String>) {
        *lock(&self.connection) = Some(result);
        self.connected.notify_all();
    }

    /// Wartet, bis das Backend bereit oder der Start gescheitert ist.
    pub fn connection(&self, timeout: Duration) -> Result<Connection, String> {
        let guard = lock(&self.connection);
        let (guard, _) = self
            .connected
            .wait_timeout_while(guard, timeout, |value| value.is_none())
            .unwrap_or_else(PoisonError::into_inner);
        guard
            .clone()
            .unwrap_or_else(|| Err("Das Backend antwortet nicht.".into()))
    }

    /// Meldet eine im nativen Dialog bestätigte Freigabe. Im Dev-Modus gibt es
    /// keinen Kanal; das Backend prüft dort keine Freigaben.
    pub fn grant(&self, kind: &str, path: &Path) -> Result<(), String> {
        let message = serde_json::json!({ "grant": kind, "path": path_text(path)? });
        match lock(&self.sidecar).as_mut() {
            Some(sidecar) => writeln!(sidecar.stdin, "{message}")
                .and_then(|()| sidecar.stdin.flush())
                .map_err(|e| format!("Backend nicht erreichbar: {e}")),
            None if cfg!(debug_assertions) => Ok(()),
            None => Err("Das Backend läuft nicht.".into()),
        }
    }

    /// Bittet das Backend zu gehen und beendet es nur, wenn es nicht reagiert.
    pub fn stop(&self) {
        let Some(mut sidecar) = lock(&self.sidecar).take() else {
            return;
        };
        let _ = writeln!(sidecar.stdin, "{{\"shutdown\":true}}");
        drop(sidecar.stdin);
        let deadline = Instant::now() + SHUTDOWN_TIMEOUT;
        while Instant::now() < deadline {
            if !matches!(sidecar.child.try_wait(), Ok(None)) {
                return;
            }
            thread::sleep(Duration::from_millis(50));
        }
        let _ = sidecar.child.kill();
        let _ = sidecar.child.wait();
    }
}

pub fn path_text(path: &Path) -> Result<&str, String> {
    path.to_str()
        .ok_or_else(|| "Der Pfad enthält ungültige Zeichen.".into())
}

/// Startet das Backend im Hintergrund, damit das Fenster sofort erscheint.
pub fn start(app: &AppHandle) {
    if cfg!(debug_assertions) {
        app.state::<Backend>().set_connection(Ok(Connection {
            port: DEV_PORT,
            session: None,
        }));
        return;
    }
    let app = app.clone();
    thread::spawn(move || {
        let backend = app.state::<Backend>();
        let result = spawn(&app, &backend);
        if result.is_err() {
            backend.stop();
        }
        backend.set_connection(result);
    });
}

fn spawn(app: &AppHandle, backend: &Backend) -> Result<Connection, String> {
    let sidecar = app
        .path()
        .resource_dir()
        .map_err(|e| format!("Programmordner nicht gefunden: {e}"))?
        .join(SIDECAR_RELATIVE);
    if !sidecar.exists() {
        return Err(format!("Backend fehlt: {}", sidecar.display()));
    }

    let mut command = Command::new(&sidecar);
    command
        .args(["--port", "0", "--managed"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(open_log(app).map_or_else(Stdio::null, Stdio::from));
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = command
        .spawn()
        .map_err(|e| format!("Backend startet nicht: {e}"))?;
    let stdin = child.stdin.take().ok_or("Prozesskanal fehlt")?;
    let stdout = child.stdout.take().ok_or("Prozesskanal fehlt")?;
    *lock(&backend.sidecar) = Some(Sidecar { child, stdin });
    wait_until_ready(stdout, READY_TIMEOUT)
}

fn wait_until_ready(
    stdout: impl Read + Send + 'static,
    timeout: Duration,
) -> Result<Connection, String> {
    let (sender, receiver) = std::sync::mpsc::channel();
    thread::spawn(move || {
        // Bis zum Ende lesen, damit das Backend nie an einem vollen Puffer hängt.
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            if let Some(connection) = parse_ready(&line) {
                let _ = sender.send(connection);
            }
        }
    });
    receiver.recv_timeout(timeout).map_err(|_| {
        "Das Backend wurde nicht rechtzeitig bereit. Details stehen in backend.log.".into()
    })
}

fn parse_ready(line: &str) -> Option<Connection> {
    let mut fields = line.trim().strip_prefix("BACKEND_READY ")?.split(' ');
    let port = fields.next()?.strip_prefix("port=")?.parse().ok()?;
    let session = fields.next()?.strip_prefix("session=")?;
    (!session.is_empty()).then(|| Connection {
        port,
        session: Some(session.to_owned()),
    })
}

/// Hängt an `backend.log` an. Ab 2 MiB wird die Datei zu `backend.old.log`.
fn open_log(app: &AppHandle) -> Option<File> {
    let folder = app.path().app_log_dir().ok()?;
    fs::create_dir_all(&folder).ok()?;
    let path: PathBuf = folder.join("backend.log");
    if fs::metadata(&path).is_ok_and(|meta| meta.len() > MAX_LOG_BYTES) {
        let _ = fs::rename(&path, folder.join("backend.old.log"));
    }
    File::options().create(true).append(true).open(path).ok()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn ready_line_carries_port_and_session() {
        assert_eq!(
            parse_ready("BACKEND_READY port=50123 session=a-b_c\r\n"),
            Some(Connection {
                port: 50123,
                session: Some("a-b_c".into())
            })
        );
    }

    #[test]
    fn incomplete_ready_lines_are_ignored() {
        for line in [
            "",
            "INFO BACKEND_READY port=1 session=a",
            "BACKEND_READY port=1",
            "BACKEND_READY port=1 session=",
            "BACKEND_READY port=99999 session=a",
        ] {
            assert_eq!(parse_ready(line), None, "{line}");
        }
    }

    #[test]
    fn waiting_ends_when_backend_exits_without_ready() {
        let started = Instant::now();
        let result = wait_until_ready(Cursor::new("Port belegt\n"), Duration::from_secs(5));
        assert!(result.is_err());
        assert!(started.elapsed() < Duration::from_secs(2));
    }

    #[test]
    fn waiting_skips_other_output() {
        let output = Cursor::new("Hinweis\nBACKEND_READY port=7 session=x\n");
        let connection = wait_until_ready(output, Duration::from_secs(5)).unwrap();
        assert_eq!(connection.port, 7);
    }

    #[test]
    fn connection_reports_failure_and_timeout() {
        let backend = Backend::default();
        assert!(backend.connection(Duration::from_millis(1)).is_err());
        backend.set_connection(Err("kaputt".into()));
        assert_eq!(
            backend.connection(Duration::ZERO),
            Err("kaputt".to_string())
        );
    }

    #[test]
    fn stop_without_sidecar_does_nothing() {
        Backend::default().stop();
    }
}
