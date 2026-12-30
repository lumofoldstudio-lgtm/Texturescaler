// Pfad-Persistenz über das Tauri-FS-Plugin.
//
// Persistiert wird nur noch zwei Werte:
//   - ``last_mode``: aktiver TopBar-Tab.
//   - ``d4_augmentation``: UI-only-Toggle.
//
// **Rückbau:** ``last_source_path`` ist raus. Der Direct-Drop-Pfad in Generieren existiert nicht
// mehr; Master-Kacheln kommen ausschließlich aus dem Composer-Adopt und sind Session-State (der
// File-Inhalt überlebt einen App-Restart sowieso nicht). Alte JSON-Dateien, die das Feld noch
// enthalten, werden weiterhin geladen — der Reader ignoriert ``last_source_path`` einfach; neue
// Schreiber lassen es weg.
//
// Speicherort: ``$APPCONFIG/texturescaler/last_paths.json``. Unter
// Windows landet das in ``%APPDATA%\texturescaler\last_paths.json``
// (Tauri-Bundle-Identifier ``texturescaler``).
//
// Im reinen Browser-Dev (``__TAURI_INTERNALS__`` fehlt) sind alle Funktionen No-Op-Stubs.

export type ActiveTab = 'generate' | 'upscale' | 'search' | 'batch';

/** Persistierter Schema-Stand. Bei Inkrementen Migrations-Logik in
 * :func:`loadLastPaths` einziehen. */
const SCHEMA_VERSION = 1;
const SUBDIR = 'texturescaler';
const FILENAME = 'last_paths.json';

export interface LastPaths {
  schema_version: number;
  last_mode: ActiveTab;
  d4_augmentation: boolean;
}

export const DEFAULT_LAST_PATHS: LastPaths = {
  schema_version: SCHEMA_VERSION,
  last_mode: 'generate',
  d4_augmentation: false,
};

function isTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

/** Liest ``last_paths.json``. Liefert ``null`` im Browser-Dev und
 * wenn die Datei fehlt / nicht parsebar ist (frischer App-Start). */
export async function loadLastPaths(): Promise<LastPaths | null> {
  if (!isTauri()) return null;
  try {
    const { BaseDirectory, exists, readTextFile } = await import(
      '@tauri-apps/plugin-fs'
    );
    const path = `${SUBDIR}/${FILENAME}`;
    const opt = { baseDir: BaseDirectory.AppConfig };
    const has = await exists(path, opt);
    if (!has) return null;
    const text = await readTextFile(path, opt);
    const parsed: unknown = JSON.parse(text);
    if (!isLastPaths(parsed)) return null;
    // Migration: alte JSON-Dateien können ein ``last_source_path``-Feld mitbringen — wir
    // ignorieren es beim Lesen und schreiben es beim nächsten Save nicht zurück.
    if (parsed.schema_version !== SCHEMA_VERSION) return null;
    return {
      schema_version: parsed.schema_version,
      last_mode: parsed.last_mode,
      d4_augmentation: parsed.d4_augmentation,
    };
  } catch {
    // Lese-Fehler (Permission, Disk, korruptes JSON) dürfen den App-
    // Start nicht blockieren — frische Defaults sind die richtige
    // Reaktion.
    return null;
  }
}

/** Schreibt ``last_paths.json``. No-Op im reinen Browser-Dev. */
export async function saveLastPaths(p: LastPaths): Promise<void> {
  if (!isTauri()) return;
  try {
    const { BaseDirectory, mkdir, writeTextFile } = await import(
      '@tauri-apps/plugin-fs'
    );
    const opt = { baseDir: BaseDirectory.AppConfig };
    // ``mkdir`` mit ``recursive`` ist idempotent; falls das Verzeichnis
    // schon existiert, kein Fehler.
    await mkdir(SUBDIR, { ...opt, recursive: true });
    await writeTextFile(`${SUBDIR}/${FILENAME}`, JSON.stringify(p, null, 2), opt);
  } catch (err) {
    // Bewusst still — Persistenz ist Bedienungs-Ergonomie, kein
    // funktionaler Pfad. In der Dev-Console sichtbar machen, damit
    // ein Capability-Scope-Fehler nicht völlig untergeht.
    console.warn('saveLastPaths fehlgeschlagen:', err);
  }
}

function isLastPaths(value: unknown): value is LastPaths {
  if (typeof value !== 'object' || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.schema_version === 'number' &&
    (v.last_mode === 'generate' ||
      v.last_mode === 'upscale' ||
      v.last_mode === 'search' ||
      v.last_mode === 'batch') &&
    typeof v.d4_augmentation === 'boolean'
  );
}
