// Library-Werkbank-Typen (Single-Source-of-Truth für libraryStore, sendToHandlers,
// library_grid_geometry, UI-Komponenten).
//
// Import-Regel: ``lib → lib``. Hier landen die Typen, sodass sowohl ``src/state/libraryStore.ts``
// (state) als auch die UI-Schicht sie schichtkonform importieren können — analog
// ``composerTypes.ts`` / ``tilesTypes.ts``.

/** Prep-Operationen (Rotation + KI-Eckenfüller) pro Library-Eintrag.
 *
 * Spiegelt :class:`backend.api.schemas.library.PrepOperations`. Identity-Pfad: ``rotate_deg ===
 * 0`` **und** ``fill_voids === 'reflect'`` markiert Bit-Identität — der Send-To-Handler skippt
 * den ``/prep``-Roundtrip in diesem Fall.
 *
 * ``fill_voids`` steuert die nach Rotation entstehenden Eck-Dreiecke:
 *
 * - ``'reflect'`` (Default) — Backend nutzt ``BORDER_REFLECT_101``, bit-identisch zum Verhalten.
 * - ``'lama'`` — Backend rotiert mit schwarzen Ecken und füllt sie per LaMa-Inpainting
 *   **einseitig**.
 * - A/B-Option neben ``'mirror'``, aber ohne Modell-Ladezeit. */
export interface PrepOperations {
  rotate_deg: number; // [-45, 45] (war [-10, 10])
  fill_voids: 'reflect' | 'lama' | 'mirror' | 'quilting';
  /** Verlustfreie 90°-Schritte **im Uhrzeigersinn** (0..3), vor der Fein-Rotation. Spiegelt
   * ``PrepOperations.rotate_quarter``.
   *
   * **Optional** (additiv, abwärts-kompatibel): das Backend-Schema hat
   * Default ``0``; Alt-Aufrufer/-Fixtures ohne das Feld bleiben gültig.
   * Produktiv-Code befüllt es immer via :func:`defaultPrepOps` + Spread.
   * Lese-Stellen klemmen defensiv mit ``?? 0``. */
  rotate_quarter?: number;
  /** Verlustfrei links↔rechts spiegeln (``np.flip`` axis=1). Optional, Backend-Default ``false``
   * (s. ``rotate_quarter``). */
  flip_h?: boolean;
  /** Verlustfrei oben↔unten spiegeln (``np.flip`` axis=0). Optional, Backend-Default ``false`` (s.
   * ``rotate_quarter``). */
  flip_v?: boolean;
  /** Optionaler Crop-Ausschnitt. Spiegelt ``PrepOperations.crop``. ``null``/weggelassen = kein
   * Crop. Wird als **letzter** Schritt nach Drehen/Füllen angewandt (WYSIWYG auf dem sichtbaren
   * Vorschau-Stand). Optional + nullable: Backend-Default ist ``null``, Alt-Aufrufer ohne das Feld
   * bleiben gültig. */
  crop?: CropRect | null;
}

/** Normalisiertes Crop-Rechteck. Spiegelt :class:`backend.api.schemas.library.CropRect`. Alle vier
 * Felder sind Fraktionen 0..1 relativ zur post-Transform-Bounding-Box (dem sichtbaren
 * Vorschau-Stand nach Quarter → Flip → Fein-Rotation → Fill). ``x+w`` / ``y+h`` dürfen
 * rechnerisch über 1 ragen (Rahmen in die schwarzen Ecken erlaubt) — das Backend klemmt den Slice
 * hart auf die Leinwand. */
export interface CropRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Initial-Rahmen beim Aktivieren des „Zuschneiden"-Tools: zentriert, 80 % der Bühne. Der User
 * zieht die Kanten/Ecken von dort aus auf das gewünschte Maß. */
export function defaultCropRect(): CropRect {
  return { x: 0.1, y: 0.1, w: 0.8, h: 0.8 };
}

/** Default-Prep-Operationen — Identity (rotate=0, fill=reflect, keine
 * verlustfreie Ausricht-Op).
 *
 * Wird vom Frontend nicht in ``prepOps`` geschrieben (Identity-Einträge
 * gehören in das Auto-Clear), sondern als Basis für ``…ops`` -Spread-
 * Operationen genutzt, wenn neue Felder additiv hinzukommen. */
export function defaultPrepOps(): PrepOperations {
  return {
    rotate_deg: 0,
    fill_voids: 'reflect',
    rotate_quarter: 0,
    flip_h: false,
    flip_v: false,
    crop: null,
  };
}

/** ``true``, wenn die Ops kein vom Original abweichendes Resultat erzeugen.
 *
 * Spiegelt das Backend-``is_identity`` (``rotate_deg == 0`` **und**
 * ``rotate_quarter == 0`` **und** keine Flips **und** kein Crop). ``fill_voids``
 * ist absichtlich irrelevant: ohne Rotation gibt es keine Voids zu füllen,
 * der Füll-Modus ändert das Resultat dann nicht. ``undefined`` (keine Ops
 * gesetzt) gilt als Identität. */
export function prepOpsAreIdentity(ops: PrepOperations | undefined): boolean {
  if (ops === undefined) return true;
  return (
    ops.rotate_deg === 0 &&
    (ops.rotate_quarter ?? 0) === 0 &&
    !(ops.flip_h ?? false) &&
    !(ops.flip_v ?? false) &&
    (ops.crop ?? null) === null
  );
}

/** „Auto-Clear-Identität": strenger als :func:`prepOpsAreIdentity`, weil sie zusätzlich
 * ``fill_voids === 'reflect'`` verlangt. Entscheidet im Commit-Pfad (PrepZone-Slider/Number,
 * Canvas-Rotations-Overlay), ob ein Ops-Eintrag gelöscht (Identity) statt geschrieben wird.
 * Geteilt zwischen :mod:`PrepZone` und der Store-Action ``commitPrepRotate``, damit beide
 * Eingabewege exakt gleich committen. */
export function prepOpsAreAutoClearable(ops: PrepOperations): boolean {
  return (
    ops.rotate_deg === 0 &&
    ops.fill_voids === 'reflect' &&
    (ops.rotate_quarter ?? 0) === 0 &&
    !(ops.flip_h ?? false) &&
    !(ops.flip_v ?? false) &&
    (ops.crop ?? null) === null
  );
}

/** Library-Eintrag im Frontend.
 *
 * Spiegelt das Backend-Schema ``LibraryEntry``, erweitert um zwei
 * Frontend-Felder:
 *
 * - ``parsed_cm`` — aus dem Filename geparste cm-Maße (Parser); ``null`` wenn kein WxH-Muster
 *   gefunden.
 * - ``status`` — ``'ok'`` solange Thumbnail lädt, ``'error'`` markiert
 *   einen korrupten/unlesbaren Eintrag (UI-Overlay „⚠ unlesbar"). */
export interface LibraryEntry {
  absolute_path: string;
  relative_path: string;
  filename: string;
  bytes: number;
  mtime: number;
  /** Erstellzeit als Unix-Timestamp. Auf Windows die echte Erstellzeit (``st_ctime``), auf Linux
   *  eine Näherung (Metadaten-Änderungszeit) — siehe Backend-Schema ``LibraryEntry.ctime``. */
  ctime: number;
  parsed_cm: { w: number; h: number } | null;
  status: 'ok' | 'error';
}

/** Sortier-Achsen für das Thumbnail-Grid (ThumbnailGrid-Sort-Header). Default ``'name'``.
 *
 * Sortiert Such-Treffer absteigend nach Score, Nicht-Treffer landen danach in Name-Sortierung.
 * Fällt analog zu ``'duplicates'`` auf ``'name'`` zurück, wenn keine Resultate vorliegen. */
/* Die Datums-Achse spaltet sich in zwei Kriterien — ``'modified'`` (``mtime``, früher ``'date'``)
 * und ``'created'``. Die Richtung lebt getrennt in :data:`SortDir`; jede Achse ist damit
 * auf-/absteigend sortierbar. */
export type SortMode =
  | 'name'
  | 'modified'
  | 'created'
  | 'size'
  | 'duplicates'
  | 'similarity';

/** Sortier-Richtung. Gilt für die vier Roh-Achsen (``name``/``modified``/``created``/``size``);
 * die Spezial-Modi ``duplicates``/``similarity`` haben ihre eigene feste Reihenfolge und
 * ignorieren die Richtung. ``'asc'`` = aufsteigend (A→Z, alt→neu, klein→groß). Default ``'asc'``
 * (Name aufsteigend wie bisher). */
export type SortDir = 'asc' | 'desc';

// Diese Typen spiegeln :class:`backend.api.schemas.search.SearchHitSchema`
// (``SearchHit``) und :class:`backend.api.schemas.duplicates.ClusterSchema`
// / :class:`ClusterMemberSchema` (``Cluster`` / ``ClusterMember``). Sie
// leben hier statt in ``src/api/types.ts``, weil sie zusätzlich vom
// State (``libraryStore``) und Helper-Modulen
// (``library_cluster_geometry``, ``duplicate_scoring``) gelesen werden —
// die generierten OpenAPI-Typen sind für Roundtrip-Bodies gedacht, die
// Domain-Typen wandern hier durch die Schichten.
// ---------------------------------------------------------------------------

/** Ein Treffer in der Library-Suche. Spiegelt :class:`backend.api.schemas.search.SearchHitSchema`. */
export interface SearchHit {
  /** POSIX-Forward-Slash-Pfad relativ zur Library-Wurzel. Frontend mappt das per
   * :func:`indexedPathToAbsolute` zurück auf ``LibraryEntry.absolute_path``. */
  relative_path: string;
  /** Score in ``[0, 100]`` — ``100 * (1 - combined_distance)``. Selbst-Match liefert ``100``. */
  score: number;
  /** Rohe Distanz in ``[0, 1]`` — Debug-Wert, UI nutzt ``score``. */
  distance: number;
}

/** Ein Mitglied in einem Duplikat-Cluster. Spiegelt
 * :class:`backend.api.schemas.duplicates.ClusterMemberSchema`. */
export interface ClusterMember {
  relative_path: string;
  /** Hamming-Distanz zum pHash-Zentroid des Clusters; der Zentroid selbst
   * trägt ``0``. Frontend mappt über :func:`mapHammingToScorePct` auf
   * das %-Badge. */
  hamming_to_centroid: number;
}

/** Eine Gruppe mit mindestens zwei pHash-aehnlichen Einträgen. Singletons leben in
 * :attr:`DuplicatesResponse.singletons`, **nicht** in ``members`` mit Länge 1. Spiegelt
 * :class:`backend.api.schemas.duplicates.ClusterSchema`. */
export interface Cluster {
  /** 0-basierter Index nach deterministischer Cluster-Sortierung im Core
   * (Sort über ``min(member.relative_path)``). */
  cluster_id: number;
  members: ClusterMember[];
}

/** Lifecycle-Status des ``_textureindex.json`` aus Frontend-Sicht.
 *
 * - ``'unknown'`` — beim ``library/open`` zurückgesetzt, noch nicht
 *   gepruft. Toggle-Klick triggert ``triggerIndex()``.
 * - ``'missing'`` — Backend hat ``409`` geliefert (Index fehlt) oder ein
 *   Index-Job wurde abgebrochen/ist fehlgeschlagen. Toggle-Klick triggert
 *   ``triggerIndex()`` neu.
 * - ``'building'`` — Index-Job läuft, Toast ist sichtbar.
 * - ``'fresh'`` — Index existiert und ist aktuell; Such-/Duplikat-Calls
 *   gehen direkt durch.
 * - ``'stale'`` — reserviert für künftige mtime-Drift-Erkennung; noch nicht aktiv gesetzt
 *   (Backend hat keinen Stale-Check). */
export type IndexStatus = 'unknown' | 'missing' | 'building' | 'fresh' | 'stale';

/** Live-Fortschritt eines laufenden Index-Jobs. ``null`` außerhalb der ``'building'``-Phase.
 * Spiegelt das WebSocket-``progress``-Event (``current`` / ``total`` / ``phase``). */
export interface IndexProgress {
  current: number;
  total: number;
  phase: string;
}

/** Bounds für ``PrepOperations.rotate_deg``. Spiegelt
 * :data:`backend.api.schemas.library.MIN_ROTATE_DEG` / :data:`MAX_ROTATE_DEG`. Von ±10° auf ±45°
 * geöffnet (Transform-Werkbank — die Vorschau-Box wächst Richtung 45° auf ~1,41× der
 * achsenparallelen Bounding-Box). */
export const MIN_ROTATE_DEG = -45.0;
export const MAX_ROTATE_DEG = 45.0;

/** Erlaubte Thumbnail-Größen. Spiegelt
 * :data:`backend.api.schemas.library.THUMBNAIL_SIZES`. */
export const THUMBNAIL_SIZES = [200, 512, 1024] as const;
export type ThumbnailSize = (typeof THUMBNAIL_SIZES)[number];

/** Maximale Anzahl ``recentPaths`` im FolderPicker-Quick-Pick. */
export const MAX_RECENT_LIBRARY_FOLDERS = 5;
