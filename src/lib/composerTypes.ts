// Typen für den Single-Tile-Composer.
//
// Eigene Datei (statt Inline in ``composerStore.ts``), weil mehrere
// Konsumenten dasselbe Format lesen müssen:
// - ``src/state/composerStore.ts`` — hält den State.
// - ``src/lib/crop_geometry.ts``   — pure Crop-Rect-Berechnung.
// - ``src/lib/buildComposeRequest.ts`` — Multipart-Body-Builder.
//
// Import-Regel: ``state → lib`` und ``lib → lib`` — hier landen die Typen, sodass beide Pfade sie
// ohne Schicht-Bruch importieren können (analog ``ZoomMode`` in ``preview_transform.ts``).
//
// **** Die Tile-Grid-Typen (``TileLibraryEntry``, ``TilePlacement``, ``ComposerBounds``,
// ``TILE_PX``) sind mit dem Tile-Grid-Composer rausgeflogen. ``TILE_PX = 512`` lebt jetzt nur noch
// backend-seitig (``LAMA_MASTER_PX``) — Frontend braucht den Wert nicht mehr, weil die
// Master-Größe aus der Compose-Response kommt (``MasterEntry.masterSizePx``).

/** Geladenes Sample-Foto. Siehe Doku in :mod:`src/state/composerStore.ts`
 * (``SampleSlice``-Kommentar). */
export interface SampleSlice {
  file: File;
  width: number;
  height: number;
  objectUrl: string;
}

/** Pan/Zoom-State des Sample-Layers + ``masterCm``.
 *
 * ``frameSizePx`` und ``frameOffsetX/Y`` (optional, Default ``null``/``0``)
 * tragen den State des asymmetrischen Edge-Drags im Crop-Canvas: ``sizePx``
 * übersteuert die Default-Share-basierte Quadrat-Kantenlänge, die beiden
 * Offsets verschieben den Frame-Mittelpunkt vom Viewport-Mittelpunkt. Der
 * Geometrie-Override wird in :file:`src/lib/crop_geometry.ts` aufgelöst. */
export interface CropSlice {
  x: number;
  y: number;
  zoom: number;
  masterCm: number;
  frameSizePx?: number | null;
  frameOffsetX?: number;
  frameOffsetY?: number;
}

/** Composer-Naht-Slice (V2). Zwei unabhängige Pixel-Werte pro Achse. Default-Wert spiegelt
 * :data:`backend.core.seamless_offset.DEFAULT_SEAM_WIDTH_PX = 41` (≅ 8 % von 512). */
export interface SeamSlice {
  pxX: number;
  pxY: number;
}

/** Persistierte Master-Kachel aus ``/api/v1/compose``. */
export interface MasterEntry {
  masterId: string;
  url: string;
  metaUrl: string;
  masterCm: number;
  masterSizePx: number;
  cropRect: { x: number; y: number; size: number };
  sourceFilename: string;
  seed: number;
  seamWidthPct: number;
  seamWidthPxX: number;
  seamWidthPxY: number;
  createdAt: string;
  previewObjectUrl: string;
}
