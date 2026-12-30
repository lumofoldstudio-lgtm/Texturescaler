// Öffnet eine Datei im OS-Standard-Bildbetrachter.
//
// Ruft das Rust-Kommando ``open_image`` (``src-tauri/src/files.rs``). Rust
// öffnet nur Bilddateien aus dem Ordner, den der Nutzer selbst gewählt hat.
//
// Im reinen Browser-Dev (``npm run dev`` statt ``npm run tauri:dev``)
// fallen wir auf ``window.open`` zurück — funktioniert in Chrome nur
// für ``file://``-Pfade nach manueller Zustimmung, aber der Test-User
// arbeitet ohnehin in der Tauri-Shell.
//
// Import-Regel: ``lib → lib``. Keine Store-/API-Imports; der ``@tauri-apps/api/core``-Import ist
// eine dynamische Tauri-Bridge und zählt nicht als Layer-Cross.

function isTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

/** Öffnet ``absolutePath`` im OS-Standard-Bildbetrachter. Wirft, wenn
 * der Tauri-Plugin-Aufruf fehlschlägt (z. B. Pfad existiert nicht oder
 * Permission fehlt) — der Aufrufer kann den Throw silent verschlucken,
 * weil das eine optionale Convenience-Aktion ist. */
export async function openInSystemViewer(absolutePath: string): Promise<void> {
  if (isTauri()) {
    const { invoke } = await import('@tauri-apps/api/core');
    await invoke('open_image', { path: absolutePath });
    return;
  }
  // Browser-Fallback. ``file://``-URLs werden von Chrome typischerweise
  // blockiert; der echte Workflow läuft in Tauri. Für Vitest-Tests
  // existiert ``window.open`` nicht zwingend — wir behandeln den
  // Fallback bewusst nicht-blockierend.
  if (typeof window !== 'undefined' && typeof window.open === 'function') {
    window.open(absolutePath, '_blank');
  }
}

/** Zeigt ``absolutePath`` im Datei-Explorer und markiert die Datei (Windows-Explorer „im Ordner
 * anzeigen"). Nutzt das Rust-Kommando ``reveal_image``. Wirft bei Fehlern; der Aufrufer kann den
 * Throw schlucken (optionale Convenience). Im reinen Browser-Dev ein No-op — es gibt keinen
 * OS-Explorer. */
export async function revealInExplorer(absolutePath: string): Promise<void> {
  if (isTauri()) {
    const { invoke } = await import('@tauri-apps/api/core');
    await invoke('reveal_image', { path: absolutePath });
  }
}
