// Nativer Save-Dialog + Sicherheits-Rückfrage für das Prep-Resultat (Library „Speichern" /
// „Speichern unter…").
//
// Die Dialoge öffnet Rust (``src-tauri/src/files.rs``). Nur der dort
// bestätigte Pfad wird dem Backend zum einmaligen Schreiben freigegeben —
// das Webview selbst kann nichts freigeben.
//
// Im reinen Browser-Dev (``npm run dev`` ohne Tauri, jsdom-Tests) fehlt
// ``__TAURI_INTERNALS__``: ``pickSavePathViaTauri`` liefert dann ``null``
// (der Aufrufer behandelt das wie einen Abbruch), und ``confirmOverwrite``
// fällt auf ``window.confirm`` zurück.
//
// Import-Regel: ``lib → lib`` — keine Store-/API-Imports.

function isTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

/** Öffnet den nativen „Speichern unter…"-Dialog und liefert den gewählten
 * absoluten Ziel-Pfad — oder ``null`` bei Abbruch (bzw. außerhalb von
 * Tauri). ``defaultName`` ist der vorgeschlagene Dateiname inkl. Endung; das
 * Format wählt das Backend anhand der Ziel-Endung. */
export async function pickSavePathViaTauri(defaultName: string): Promise<string | null> {
  if (!isTauri()) return null;
  const { invoke } = await import('@tauri-apps/api/core');
  return invoke<string | null>('pick_save_path', { defaultName });
}

/** Native Rückfrage vor dem Überschreiben von ``absolutePath``. Liefert
 * ``true`` bei Bestätigung. */
export async function confirmOverwrite(absolutePath: string): Promise<boolean> {
  if (isTauri()) {
    const { invoke } = await import('@tauri-apps/api/core');
    return invoke<boolean>('confirm_overwrite', { path: absolutePath });
  }
  return window.confirm(
    `Originaldatei überschreiben?\n\n${absolutePath}\n\nDas lässt sich nicht rückgängig machen.`,
  );
}
