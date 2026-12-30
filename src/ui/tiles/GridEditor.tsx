// Grid-Editor für den Kacheln-Modus.
//
// Drei Verantwortlichkeiten:
//   1. **Komposit-Vorschau** der aktuellen Grid-Konfiguration mit CSS-
//      Transformen pro Zelle (kein Backend-Roundtrip — User soll Layout
//      live sehen). Reihenfolge der Transformen ist Vertrag aus
//      :mod:`backend.core.tile_compose`: ``rot90 -> flip_x -> flip_y``.
//   2. **Edge-Add-Pfeile** an Aussenkanten: ein Pfeil rechts, ein Pfeil unten, ein Eck-Pfeil
//      unten-rechts. Klick fügt ein ganzes Reihe/Spalte hinzu (resp. eine einzelne Zelle
//      in der Ecke), jede neue Zelle mit Auto-Spiegelung relativ zum vorhandenen Nachbarn (visuell
//      schon „nahtlos" vor LaMa).
//   3. **Per-Cell-Toolbar:** Rotate-90, Flip-X, Flip-Y, Remove. Rotate
//      cycelt 0->1->2->3 bei quadratischen Kacheln, 0->2 bei rechteckigen
//      (Backend verbietet rot90 in {1,3} für A!=B — vgl.
//      :func:`backend.core.tile_compose.compose_grid`). Remove ist nur
//      aktiv, wenn das Löschen das Grid rechteckig-loehrlos lässt.
//
// **Composite-Preview-Inhalt:** jede Zelle zeigt den **gecroppten**
// Sample-Bereich. Ohne gemessenen Viewport (Tests / Initialisierung) ist
// das Crop-Rect 0; die Zelle bleibt dann einfarbig (kein Foto) — Layout
// + Transformen bleiben aber sichtbar.
//
// Import-Regel: ``ui → state, ui, lib``.

import { useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react';

import { api, resolveServerUrl } from '../../api/client';
import type { components } from '../../api/types';
import { buildTilesCellFillRequest } from '../../lib/buildTilesCellFillRequest';
import {
  TILES_MAX_CELL_FINE_ANGLE_DEG,
  TILES_MAX_CELL_ZOOM,
  TILES_MAX_COMPOSITE_PX,
  TILES_MIN_CELL_FINE_ANGLE_DEG,
  TILES_MIN_CELL_ZOOM,
  type CellTransform,
  type GridLayout,
} from '../../lib/tilesTypes';
import { computeTilesCropRectInPhotoPx } from '../../lib/tiles_crop_geometry';
import {
  tilesCellKey,
  useTilesCellBakes,
  useTilesCrop,
  useTilesGrid,
  useTilesSample,
  useTilesStore,
} from '../../state/tilesStore';

import { ModePikto } from '../pictograms/Pictograms';

import styles from './GridEditor.module.css';

type TilesCellFillResponse = components['schemas']['TilesCellFillResponse'];

/** Schickt einen ``POST /api/v1/tiles-cell-fill``-Multipart-Request. Spiegelt ``postTilesCompose``
 * aus :file:`TilesGridToolbar.tsx`. */
async function postTilesCellFill(
  formData: FormData,
): Promise<TilesCellFillResponse> {
  const client = await api();
  const { data, error, response } = await client.POST('/api/v1/tiles-cell-fill', {
    body: {
      source: '' as unknown as string,
      params: '' as unknown as string,
    },
    bodySerializer: () => formData,
  });
  if (error !== undefined || data === undefined) {
    let detail: string | undefined;
    try {
      const body = (error ?? {}) as { detail?: unknown };
      if (typeof body.detail === 'string') {
        detail = body.detail;
      }
    } catch {
      /* error war kein Objekt — Status bleibt die einzige Info. */
    }
    const suffix = detail !== undefined ? ` — ${detail}` : '';
    throw new Error(
      `POST /tiles-cell-fill fehlgeschlagen (HTTP ${response.status})${suffix}`,
    );
  }
  return data;
}

/** Holt das gebackene Zell-Raster-PNG als Blob + ObjectURL fürs ``<img src>``
 * im Editor. */
async function downloadCellPreview(cellUrl: string): Promise<string> {
  const absUrl = await resolveServerUrl(cellUrl);
  const resp = await fetch(absUrl);
  if (!resp.ok) {
    throw new Error(`GET ${cellUrl} fehlgeschlagen (HTTP ${resp.status})`);
  }
  const blob = await resp.blob();
  return URL.createObjectURL(blob);
}

/** Per-Zellen-Backe-Status für die lokale UI (Spinner/Fehler-Tooltip). */
type CellBakeState = { status: 'running' | 'error'; message?: string };

/** Feldweise Transform-Gleichheit zweier Zellen (rot90/flip/zoom/fine_angle).
 * Genutzt vom Bake-Stale-Guard: ändert sich der Transform während des
 * Roundtrips, gehört das gebackene Raster nicht mehr zur Zelle. */
function cellTransformEq(a: CellTransform, b: CellTransform): boolean {
  return (
    a.rot90 === b.rot90 &&
    a.flip_x === b.flip_x &&
    a.flip_y === b.flip_y &&
    (a.zoom ?? 1) === (b.zoom ?? 1) &&
    (a.fine_angle_deg ?? 0) === (b.fine_angle_deg ?? 0)
  );
}

/** Untergrenze für Spalten/Zeilen — eine Achse mit 0 wäre ein leeres
 * Grid und vom Compose-Endpoint verboten. */
const SHAPE_MIN = 1;

/** Präsentations-Caps für die Inputs. Echte Limits aus
 * ``TILES_MAX_COMPOSITE_PX`` werden zusätzlich on-the-fly aus
 * ``tileWPx``/``tileHPx`` berechnet (siehe ``maxCols``/``maxRows``). */
const SHAPE_INPUT_MAX = 12;

interface ShapePreset {
  /** Stabiler Key + Aria-Label-Fragment. */
  key: string;
  /** Sichtbare Beschriftung im Button. */
  label: string;
  rows: number;
  cols: number;
}

/** Schnellzugriffe analog ``MasterTilingPreview`` im Nahtlos-Modus.
 * ``1×1`` ist nützlich, um das Grid auf die Single-Tile-Ansicht
 * zurückzusetzen, ohne den Cell-Remove-Button mehrfach klicken zu
 * müssen. */
const SHAPE_PRESETS: ShapePreset[] = [
  { key: '1x1', label: '1 × 1', rows: 1, cols: 1 },
  { key: '2x1', label: '2 × 1', rows: 1, cols: 2 },
  { key: '3x1', label: '3 × 1', rows: 1, cols: 3 },
  { key: '3x2', label: '3 × 2', rows: 2, cols: 3 },
];

export interface GridEditorProps {
  /** Wenn ``true``, sind alle Bedien-Elemente disabled (kein Sample
   * geladen). Layout wird trotzdem gerendert, damit die UI ruhig
   * bleibt. */
  disabled?: boolean;
  /** Optional: Viewport des ``TilesCropCanvas`` aus :file:`TilesPanel.tsx`.
   * Wird gebraucht, um aus ``crop.x/y/zoom`` das Foto-Pixel-Crop-Rect
   * abzuleiten — das die einzelnen Zellen als Sample-Ausschnitt anzeigen.
   * Ohne Viewport (z. B. in Tests vor ResizeObserver-Tick) fällt die
   * Vorschau auf einfarbige Zellen zurück. */
  viewport?: { w: number; h: number };
}

/** Fallback-Pixelmasse, falls ResizeObserver noch nicht gemessen hat
 * (Initial-Render, jsdom-Tests). Die echten Werte kommen aus der
 * ``.viewport``-Box per :func:`ResizeObserver`; deren ``padding-right`` /
 * ``padding-bottom`` (jeweils 32 px in CSS) halten Platz für die Edge-
 * Add-Pfeile frei, sodass die Pfeile sichtbar bleiben. */
const PREVIEW_FALLBACK_W = 320;
const PREVIEW_FALLBACK_H = 320;
const PREVIEW_MIN_PX = 80;

interface GridDims {
  rows: number;
  cols: number;
}

function gridDims(grid: GridLayout): GridDims {
  let rows = 0;
  let cols = 0;
  for (const cell of grid) {
    if (cell.row + 1 > rows) rows = cell.row + 1;
    if (cell.col + 1 > cols) cols = cell.col + 1;
  }
  return { rows, cols };
}

function findCell(
  grid: GridLayout,
  row: number,
  col: number,
): CellTransform | undefined {
  return grid.find((c) => c.row === row && c.col === col);
}

/** Schrittfaktor pro Zoom-Klick (multiplikativ). */
const CELL_ZOOM_STEP = 1.25;

/** Clamp auf die Per-Kachel-Zoom-Bounds. */
function clampCellZoom(z: number): number {
  return Math.max(TILES_MIN_CELL_ZOOM, Math.min(TILES_MAX_CELL_ZOOM, z));
}

/** Schrittweite pro Fein-Dreh-Klick in Grad. */
const CELL_FINE_ANGLE_STEP_DEG = 1;

/** Clamp auf die Per-Kachel-Fein-Winkel-Bounds. */
function clampCellFineAngle(deg: number): number {
  return Math.max(
    TILES_MIN_CELL_FINE_ANGLE_DEG,
    Math.min(TILES_MAX_CELL_FINE_ANGLE_DEG, deg),
  );
}

/** Cycelt rot90 mit Berücksichtigung der quadratisch/rechteckig-
 * Regel. */
function nextRot90(current: 0 | 1 | 2 | 3, square: boolean): 0 | 1 | 2 | 3 {
  if (square) {
    return ((current + 1) % 4) as 0 | 1 | 2 | 3;
  }
  return current === 0 ? 2 : 0;
}

/** Baut ein rechteckiges Grid in der gewünschten Form ``rows × cols``.
 *
 * - Vorhandene Zellen, die in das neue Rechteck passen, werden mit ihrem
 *   Transform beibehalten (User-Anpassungen überleben Shape-Wechsel).
 * - Neue Zellen erben die ``rot90``-Achse der Basiszelle ``(0, 0)`` und
 *   werden per Auto-Mirror gespiegelt — gleiche Konvention wie die
 *   Edge-Add-Pfeile: ``flip_x`` alterniert mit der Spalte, ``flip_y``
 *   mit der Reihe.
 *
 * Begründung: Presets und der „Frei"-Mode sollen sich genauso „nahtlos"
 * anfühlen wie das Wachsen über Edge-Add. Wenn der User bereits eine
 * (0, 0) per Rotate/Flip angepasst hat, bleibt dieser Look erhalten und
 * jede neue Zelle spiegelt darauf bezogen. */
function applyGridShape(
  grid: GridLayout,
  rows: number,
  cols: number,
): GridLayout {
  const base = findCell(grid, 0, 0) ?? {
    row: 0,
    col: 0,
    rot90: 0 as 0 | 1 | 2 | 3,
    flip_x: false,
    flip_y: false,
  };
  const result: GridLayout = [];
  for (let r = 0; r < rows; r += 1) {
    for (let c = 0; c < cols; c += 1) {
      const existing = findCell(grid, r, c);
      if (existing !== undefined) {
        result.push(existing);
      } else {
        const colOdd = c % 2 === 1;
        const rowOdd = r % 2 === 1;
        result.push({
          row: r,
          col: c,
          rot90: base.rot90,
          flip_x: base.flip_x !== colOdd,
          flip_y: base.flip_y !== rowOdd,
        });
      }
    }
  }
  return result;
}

export function GridEditor({ disabled = false, viewport }: GridEditorProps) {
  const grid = useTilesGrid();
  const crop = useTilesCrop();
  const sample = useTilesSample();
  const cellBakes = useTilesCellBakes();
  const addCell = useTilesStore((s) => s.addCell);
  const updateCell = useTilesStore((s) => s.updateCell);
  const removeCell = useTilesStore((s) => s.removeCell);
  const setGrid = useTilesStore((s) => s.setGrid);
  const setCellBake = useTilesStore((s) => s.setCellBake);

  // Lokaler Per-Zellen-Backe-Status (running/error), key ``"row/col"``. Das
  // Ergebnis selbst (cellId + previewObjectUrl) liegt im Store-Slice
  // ``cellBakes``; hier steht nur der flüchtige Lifecycle für Spinner +
  // Fehler-Tooltip.
  const [bakeState, setBakeState] = useState<Record<string, CellBakeState>>({});

  const viewportRef = useRef<HTMLDivElement | null>(null);
  const [previewBox, setPreviewBox] = useState<{ w: number; h: number }>({
    w: PREVIEW_FALLBACK_W,
    h: PREVIEW_FALLBACK_H,
  });

  // Unmount-Wächter für den asynchronen Per-Zellen-Bake: eine spät zurückkommende Antwort darf
  // nach dem Unmount weder ``setState`` noch ``setCellBake`` rufen (sonst State-Leak +
  // React-Warnung).
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    const el = viewportRef.current;
    if (el === null) return;
    const update = () => {
      // Das innere ``.viewport`` (mit Edge-Buttons) bekommt die volle
      // ``viewportArea`` abzüglich der Pfeil-Reserve (32 px rechts/unten
      // im ``.viewport``-Padding). Wir berechnen die nutzbare Grid-Box
      // direkt: verfügbare ``clientWidth`` minus die 32 px Pfeil-Reserve.
      const w = Math.max(PREVIEW_MIN_PX, el.clientWidth - 32);
      const h = Math.max(PREVIEW_MIN_PX, el.clientHeight - 32);
      setPreviewBox({ w, h });
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => {
      ro.disconnect();
    };
  }, []);

  const { rows, cols } = gridDims(grid);
  const compositeW = cols * crop.tileWPx;
  const compositeH = rows * crop.tileHPx;
  const square = crop.tileWPx === crop.tileHPx;

  // Vorschau-Skalierung: fülle die verfügbare ``previewBox`` so weit
  // wie möglich aus (vorher gab es einen 1.0-Cap → kleine Composits
  // blieben winzig). Bei degenerierter Eingabe (Grid leer / Tile 0)
  // fallen wir auf 1.0 zurück, damit kein Div-by-zero passiert.
  const scale = useMemo(() => {
    if (compositeW <= 0 || compositeH <= 0) return 1;
    return Math.min(previewBox.w / compositeW, previewBox.h / compositeH);
  }, [compositeW, compositeH, previewBox.w, previewBox.h]);

  const cellPxW = crop.tileWPx * scale;
  const cellPxH = crop.tileHPx * scale;

  // Crop-Rect in Foto-Pixeln — leer ohne Viewport/Sample.
  const cropRect = useMemo(() => {
    if (sample === null || viewport === undefined) return null;
    if (viewport.w <= 0 || viewport.h <= 0) return null;
    return computeTilesCropRectInPhotoPx(crop, viewport, sample);
  }, [sample, crop, viewport]);

  // Limit-Check je Pfeil. Disable + Tooltip wenn nächste Add das Limit reissen würde. Auch
  // disabled, wenn ``disabled``-Prop gesetzt.
  const canAddRight =
    !disabled && cols >= 1 && (cols + 1) * crop.tileWPx <= TILES_MAX_COMPOSITE_PX;
  const canAddBottom =
    !disabled && rows >= 1 && (rows + 1) * crop.tileHPx <= TILES_MAX_COMPOSITE_PX;
  const canAddCorner = canAddRight && canAddBottom;

  // Tile-Pixel-Limit in Spalten/Zeilen umgerechnet. Bei tileWPx=0
  // (degenerierter Default vor Sample-Load) bleibt der UI-Cap stehen.
  const maxColsByPx = crop.tileWPx > 0
    ? Math.max(SHAPE_MIN, Math.floor(TILES_MAX_COMPOSITE_PX / crop.tileWPx))
    : SHAPE_INPUT_MAX;
  const maxRowsByPx = crop.tileHPx > 0
    ? Math.max(SHAPE_MIN, Math.floor(TILES_MAX_COMPOSITE_PX / crop.tileHPx))
    : SHAPE_INPUT_MAX;
  const maxCols = Math.min(SHAPE_INPUT_MAX, maxColsByPx);
  const maxRows = Math.min(SHAPE_INPUT_MAX, maxRowsByPx);

  const applyShape = (nextRows: number, nextCols: number) => {
    if (disabled) return;
    const r = Math.max(SHAPE_MIN, Math.min(maxRows, Math.round(nextRows)));
    const c = Math.max(SHAPE_MIN, Math.min(maxCols, Math.round(nextCols)));
    if (r === rows && c === cols) return;
    setGrid(applyGridShape(grid, r, c));
  };

  const handlePreset = (preset: ShapePreset) => {
    applyShape(preset.rows, preset.cols);
  };

  const handleShapeInputChange = (axis: 'rows' | 'cols') => (
    event: ChangeEvent<HTMLInputElement>,
  ) => {
    const raw = Number(event.target.value);
    if (!Number.isFinite(raw)) return;
    if (axis === 'rows') {
      applyShape(raw, cols);
    } else {
      applyShape(rows, raw);
    }
  };

  const presetFits = (preset: ShapePreset): boolean =>
    preset.rows <= maxRows && preset.cols <= maxCols;

  const handleAddColumnRight = () => {
    if (!canAddRight) return;
    const newCol = cols;
    for (let r = 0; r < rows; r += 1) {
      const neighbor = findCell(grid, r, newCol - 1);
      if (neighbor === undefined) continue;
      addCell({
        row: r,
        col: newCol,
        rot90: neighbor.rot90,
        flip_x: !neighbor.flip_x,
        flip_y: neighbor.flip_y,
      });
    }
  };

  const handleAddRowBottom = () => {
    if (!canAddBottom) return;
    const newRow = rows;
    for (let c = 0; c < cols; c += 1) {
      const neighbor = findCell(grid, newRow - 1, c);
      if (neighbor === undefined) continue;
      addCell({
        row: newRow,
        col: c,
        rot90: neighbor.rot90,
        flip_x: neighbor.flip_x,
        flip_y: !neighbor.flip_y,
      });
    }
  };

  const handleAddCorner = () => {
    if (!canAddCorner) return;
    // Erst Spalte + Reihe einzeln, dann die Ecke. Reihenfolge: erst
    // den vorhandenen ``maxCorner`` lesen, dann die zwei Hilfs-Adds,
    // dann die echte Eck-Zelle nachschieben (sonst doppeln wir die
    // Ecke über addCell-Replace-Semantik).
    const oldCorner = findCell(grid, rows - 1, cols - 1);
    handleAddColumnRight();
    handleAddRowBottom();
    if (oldCorner !== undefined) {
      addCell({
        row: rows,
        col: cols,
        rot90: oldCorner.rot90,
        flip_x: !oldCorner.flip_x,
        flip_y: !oldCorner.flip_y,
      });
    }
  };

  // Per-Kachel-Zoom: skaliert den Zell-Inhalt zentriert. ``dir`` +1 = hineinzoomen, -1 =
  // herauszoomen. No-op an der jeweiligen Grenze.
  const handleCellZoom = (cell: CellTransform, dir: 1 | -1) => {
    if (disabled) return;
    const current = cell.zoom ?? 1;
    const next = clampCellZoom(
      dir > 0 ? current * CELL_ZOOM_STEP : current / CELL_ZOOM_STEP,
    );
    if (next === current) return;
    updateCell(cell.row, cell.col, { zoom: next });
  };

  // Per-Kachel-Fein-Drehung: dreht den Zell-Inhalt zentriert. ``dir`` +1 = im Uhrzeigersinn, -1 =
  // gegen den Uhrzeigersinn. No-op an der jeweiligen Grenze.
  const handleCellFineAngle = (cell: CellTransform, dir: 1 | -1) => {
    if (disabled) return;
    const current = cell.fine_angle_deg ?? 0;
    const next = clampCellFineAngle(current + dir * CELL_FINE_ANGLE_STEP_DEG);
    if (next === current) return;
    updateCell(cell.row, cell.col, { fine_angle_deg: next });
  };

  // „Ecken füllen": backt **diese** Zelle über ``POST /tiles-cell-fill`` (drehen/zoomen +
  // Quilting-Void-Füllung), persistiert das Raster backend-seitig und legt cellId + Preview-URL
  // in den Store. Danach zeigt die Zelle das gefüllte Raster statt der CSS-Voids und das
  // Komponieren platziert es (filled_cell_id). Optionaler Per-Zellen-Schritt.
  const handleCellBake = async (cell: CellTransform) => {
    if (disabled || sample === null || viewport === undefined) return;
    const key = tilesCellKey(cell.row, cell.col);
    try {
      const request = buildTilesCellFillRequest({ sample, crop, cell, viewport });
      const formData = new FormData();
      formData.append('source', request.sourceBlob, request.sourceFilename);
      formData.append('params', JSON.stringify(request.params));

      setBakeState((prev) => ({ ...prev, [key]: { status: 'running' } }));
      const response = await postTilesCellFill(formData);
      const previewObjectUrl = await downloadCellPreview(response.cell_url);
      // Stale-Guard (Fix): während des Roundtrips kann die Zelle unmounten, ihren Transform
      // ändern (jeder ``updateCell`` droppt den Bake im Store) oder der Crop kann sich
      // verschieben (``setCropPan`` & Co. droppen ALLE Bakes). In all diesen Fällen gehört das
      // frisch gebackene Raster nicht mehr zu (row, col) — die Object-URL hier freigeben und
      // verwerfen, statt sie an die geänderte Zelle zu binden (sonst Leak + falsches Bild).
      const live = useTilesStore.getState();
      const liveCell = live.grid.find(
        (c) => c.row === cell.row && c.col === cell.col,
      );
      if (
        !mountedRef.current ||
        live.crop !== crop ||
        liveCell === undefined ||
        !cellTransformEq(liveCell, cell)
      ) {
        try {
          URL.revokeObjectURL(previewObjectUrl);
        } catch {
          /* URL evtl. schon ungültig — ignorieren */
        }
        if (mountedRef.current) {
          setBakeState((prev) => {
            const next = { ...prev };
            delete next[key];
            return next;
          });
        }
        return;
      }
      setCellBake(cell.row, cell.col, {
        cellId: response.cell_id,
        previewObjectUrl,
      });
      setBakeState((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
    } catch (err) {
      if (!mountedRef.current) return;
      setBakeState((prev) => ({
        ...prev,
        [key]: {
          status: 'error',
          message:
            err instanceof Error ? err.message : 'Ecken-füllen fehlgeschlagen',
        },
      }));
    }
  };

  return (
    <div className={styles.editor} aria-label="Grid-Editor">
      <header className={styles.header}>
        <h3 className={styles.title}>Grid {cols}×{rows}</h3>
        <span className={styles.sub}>
          {compositeW}×{compositeH} px (max {TILES_MAX_COMPOSITE_PX})
        </span>
      </header>
      <div
        className={styles.shapeToolbar}
        role="group"
        aria-label="Grid-Form (Spalten × Zeilen)"
      >
        {SHAPE_PRESETS.map((preset) => {
          const active = preset.rows === rows && preset.cols === cols;
          const fits = presetFits(preset);
          return (
            <button
              key={preset.key}
              type="button"
              className={
                active
                  ? `${styles.presetButton} ${styles.presetButtonActive}`
                  : styles.presetButton
              }
              onClick={() => handlePreset(preset)}
              disabled={disabled || !fits}
              aria-label={`Preset ${preset.label}`}
              title={
                fits
                  ? `${preset.label} Kacheln`
                  : `Preset ${preset.label} überschreitet das Komposit-Limit ${TILES_MAX_COMPOSITE_PX} px`
              }
            >
              {preset.label}
            </button>
          );
        })}
        <div className={styles.shapeFields}>
          <label className={styles.shapeLabel}>
            Spalten
            <input
              type="number"
              min={SHAPE_MIN}
              max={maxCols}
              step={1}
              value={cols}
              disabled={disabled}
              onChange={handleShapeInputChange('cols')}
              className={styles.shapeInput}
              aria-label="Anzahl Spalten"
            />
          </label>
          <label className={styles.shapeLabel}>
            Zeilen
            <input
              type="number"
              min={SHAPE_MIN}
              max={maxRows}
              step={1}
              value={rows}
              disabled={disabled}
              onChange={handleShapeInputChange('rows')}
              className={styles.shapeInput}
              aria-label="Anzahl Zeilen"
            />
          </label>
        </div>
      </div>
      <div className={styles.viewportArea} ref={viewportRef}>
      <div
        className={styles.viewport}
        style={
          {
            ['--grid-cols' as string]: String(cols),
            ['--grid-rows' as string]: String(rows),
            ['--cell-w' as string]: `${cellPxW}px`,
            ['--cell-h' as string]: `${cellPxH}px`,
          } as React.CSSProperties
        }
      >
        <div
          className={styles.grid}
          style={{
            gridTemplateRows: `repeat(${rows}, ${cellPxH}px)`,
            gridTemplateColumns: `repeat(${cols}, ${cellPxW}px)`,
          }}
        >
          {grid
            .slice()
            .sort((a, b) => (a.row - b.row) * 1000 + (a.col - b.col))
            .map((cell) => {
              const isLastInRow = cell.col === cols - 1;
              const isLastInCol = cell.row === rows - 1;
              // 🗑 entfernt **nur diese eine Zelle** (Entscheidung
              /// Aktiv,
              // sobald mehr als eine Zelle existiert; die letzte Zelle bleibt
              // gesperrt, damit das Grid nie leer wird (Compose verbietet das).
              // Ein Einzel-Remove kann das Rechteck löchrig machen — der
              // betroffene Slot wird beim Komponieren schwarz (tile_compose
              // zero-init). Die Komposit-Vorschau zeigt das Loch sofort, sodass
              /// Man die Rest-Zellen der Reihe/Spalte nachziehen kann.
              const removable = grid.length > 1;
              const rotateDeg = cell.rot90 * 90;
              const flipX = cell.flip_x ? -1 : 1;
              const flipY = cell.flip_y ? -1 : 1;
              const cellZoom = cell.zoom ?? 1;
              const fineAngle = cell.fine_angle_deg ?? 0;
              const cellKey = tilesCellKey(cell.row, cell.col);
              const bake = cellBakes[cellKey];
              const cellBakeState = bakeState[cellKey];
              const isBaking = cellBakeState?.status === 'running';
              // Identitäts-Zellen (kein Zoom/Fein-Winkel) haben keine Voids —
              // „Ecken füllen" ist dort ein No-op-Plain-Copy. Button bleibt
              // sichtbar (optionaler Per-Zellen-Schritt), aber disabled, um
              // sinnloses Backen zu vermeiden.
              const hasVoids = cellZoom !== 1 || fineAngle !== 0;
              // CSS-Transform-Stack: rechts nach links angewendet, also
              // rechts steht ``rotate`` (rot90), dann ``flip_x``, ``flip_y``,
              // und ganz links die gemeinsame Fein-Winkel-+-Zoom-Stufe.
              // Vertrag aus :mod:`tile_compose`: pixel-order = rot90 ->
              /// flip_x -> flip_y -> (fine_angle + zoom); die
              // letzte Stufe ist die äußerste (linkeste) Transform.
              // Vorzeichen: cv2.getRotationMatrix2D dreht bei positivem
              // Winkel gegen den Uhrzeigersinn, CSS ``rotate`` im
              // Uhrzeigersinn — daher wird der Fein-Winkel hier negiert,
              /// damit Vorschau und Backend deckungsgleich bleiben.
              const transform = `scale(${cellZoom}) rotate(${-fineAngle}deg) scaleY(${flipY}) scaleX(${flipX}) rotate(${rotateDeg}deg)`;

              const bgStyle: React.CSSProperties = {};
              if (sample !== null && cropRect !== null && cropRect.w > 0 && cropRect.h > 0) {
                const sx = cellPxW / cropRect.w;
                const sy = cellPxH / cropRect.h;
                bgStyle.backgroundImage = `url(${sample.objectUrl})`;
                bgStyle.backgroundSize = `${sample.width * sx}px ${sample.height * sy}px`;
                bgStyle.backgroundPosition = `${-cropRect.x * sx}px ${-cropRect.y * sy}px`;
                bgStyle.backgroundRepeat = 'no-repeat';
              }

              return (
                <div
                  key={`${cell.row}/${cell.col}`}
                  className={styles.cell}
                  data-row={cell.row}
                  data-col={cell.col}
                >
                  {bake !== undefined ? (
                    // Gebackenes Raster: bereits voll transformiert + Voids
                    // gefüllt (Slot-Maße), daher ohne CSS-Transform direkt
                    /// füllend. Ersetzt die schwarzen CSS-Dreiecke.
                    <img
                      className={styles.cellBaked}
                      src={bake.previewObjectUrl}
                      alt={`Gefülltes Raster Zelle (${cell.row}, ${cell.col})`}
                      draggable={false}
                    />
                  ) : (
                    <div
                      className={styles.cellInner}
                      style={{ ...bgStyle, transform }}
                      aria-hidden="true"
                    />
                  )}
                  <div className={styles.cellOverlay}>
                    <button
                      type="button"
                      className={styles.cellBtn}
                      onClick={() =>
                        updateCell(cell.row, cell.col, {
                          rot90: nextRot90(cell.rot90, square),
                        })
                      }
                      disabled={disabled || (!square && cell.rot90 !== 0 && cell.rot90 !== 2)}
                      aria-label={`Zelle (${cell.row}, ${cell.col}) drehen`}
                      title={
                        square
                          ? 'Drehen (90° im Uhrzeigersinn)'
                          : 'Drehen (nur 180°, weil Kachel rechteckig)'
                      }
                    >
                      ⟳
                    </button>
                    <button
                      type="button"
                      className={`${styles.cellBtn} ${cell.flip_x ? styles.cellBtnActive : ''}`}
                      onClick={() =>
                        updateCell(cell.row, cell.col, { flip_x: !cell.flip_x })
                      }
                      disabled={disabled}
                      aria-label={`Zelle (${cell.row}, ${cell.col}) horizontal spiegeln`}
                      title="Horizontal spiegeln"
                    >
                      ⇋
                    </button>
                    <button
                      type="button"
                      className={`${styles.cellBtn} ${cell.flip_y ? styles.cellBtnActive : ''}`}
                      onClick={() =>
                        updateCell(cell.row, cell.col, { flip_y: !cell.flip_y })
                      }
                      disabled={disabled}
                      aria-label={`Zelle (${cell.row}, ${cell.col}) vertikal spiegeln`}
                      title="Vertikal spiegeln"
                    >
                      ⇵
                    </button>
                    <button
                      type="button"
                      className={styles.cellBtn}
                      onClick={() => handleCellZoom(cell, -1)}
                      disabled={disabled || cellZoom <= TILES_MIN_CELL_ZOOM}
                      aria-label={`Zelle (${cell.row}, ${cell.col}) herauszoomen`}
                      title="Herauszoomen (Inhalt verkleinern)"
                    >
                      <svg
                        viewBox="0 0 24 24"
                        width="14"
                        height="14"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                      >
                        <circle cx="10.5" cy="10.5" r="6.5" />
                        <line x1="21" y1="21" x2="15.1" y2="15.1" />
                        <line x1="7.5" y1="10.5" x2="13.5" y2="10.5" />
                      </svg>
                    </button>
                    <button
                      type="button"
                      className={styles.cellBtn}
                      onClick={() => handleCellZoom(cell, 1)}
                      disabled={disabled || cellZoom >= TILES_MAX_CELL_ZOOM}
                      aria-label={`Zelle (${cell.row}, ${cell.col}) hineinzoomen`}
                      title="Hineinzoomen (Inhalt vergrößern)"
                    >
                      <svg
                        viewBox="0 0 24 24"
                        width="14"
                        height="14"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                      >
                        <circle cx="10.5" cy="10.5" r="6.5" />
                        <line x1="21" y1="21" x2="15.1" y2="15.1" />
                        <line x1="10.5" y1="7.5" x2="10.5" y2="13.5" />
                        <line x1="7.5" y1="10.5" x2="13.5" y2="10.5" />
                      </svg>
                    </button>
                    <button
                      type="button"
                      className={styles.cellBtn}
                      onClick={() => handleCellFineAngle(cell, 1)}
                      disabled={disabled || fineAngle >= TILES_MAX_CELL_FINE_ANGLE_DEG}
                      aria-label={`Zelle (${cell.row}, ${cell.col}) gegen den Uhrzeigersinn fein drehen`}
                      title="Fein drehen gegen den Uhrzeigersinn (+1°)"
                    >
                      <svg
                        viewBox="0 0 24 24"
                        width="14"
                        height="14"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                      >
                        <path d="M 6 14 A 7 7 0 1 1 8 18.5" />
                        <path d="M 2.6 11 L 6 14 L 9 11.5" />
                      </svg>
                    </button>
                    <button
                      type="button"
                      className={styles.cellBtn}
                      onClick={() => handleCellFineAngle(cell, -1)}
                      disabled={disabled || fineAngle <= TILES_MIN_CELL_FINE_ANGLE_DEG}
                      aria-label={`Zelle (${cell.row}, ${cell.col}) im Uhrzeigersinn fein drehen`}
                      title="Fein drehen im Uhrzeigersinn (−1°)"
                    >
                      <svg
                        viewBox="0 0 24 24"
                        width="14"
                        height="14"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                      >
                        <path d="M 18 14 A 7 7 0 1 0 16 18.5" />
                        <path d="M 21.4 11 L 18 14 L 15 11.5" />
                      </svg>
                    </button>
                    <button
                      type="button"
                      className={`${styles.cellBtn} ${bake !== undefined ? styles.cellBtnActive : ''}`}
                      onClick={() => {
                        void handleCellBake(cell);
                      }}
                      disabled={disabled || isBaking || !hasVoids}
                      aria-label={`Zelle (${cell.row}, ${cell.col}) Ecken füllen`}
                      title={
                        !hasVoids
                          ? 'Ecken füllen — erst zoomen oder fein drehen (sonst keine Voids)'
                          : cellBakeState?.status === 'error'
                            ? `Backen fehlgeschlagen: ${cellBakeState.message}`
                            : bake !== undefined
                              ? 'Ecken gefüllt — erneut backen (überschreibt)'
                              : 'Ecken füllen (Voids backen, optionaler Schritt)'
                      }
                    >
                      {isBaking ? (
                        '…'
                      ) : (
                        <span className={styles.cellFillIcon} aria-hidden="true">
                          <ModePikto mode="fill" variant="a" />
                        </span>
                      )}
                    </button>
                    <button
                      type="button"
                      className={styles.cellBtn}
                      onClick={() => removeCell(cell.row, cell.col)}
                      disabled={disabled || !removable}
                      aria-label={`Zelle (${cell.row}, ${cell.col}) entfernen`}
                      title={
                        removable
                          ? 'Diese Zelle entfernen'
                          : 'Letzte Zelle — das Grid darf nicht leer werden'
                      }
                    >
                      🗑
                    </button>
                  </div>
                  <span className={styles.cellLabel}>
                    {cell.row},{cell.col}
                    {cellZoom !== 1 ? ` · ${Math.round(cellZoom * 100)}%` : ''}
                    {fineAngle !== 0 ? ` · ${fineAngle > 0 ? '+' : ''}${fineAngle}°` : ''}
                    {bake !== undefined ? ' · ▦' : ''}
                    {cellBakeState?.status === 'error' ? ' · ⚠' : ''}
                    {isLastInRow ? ' →' : ''}
                    {isLastInCol ? ' ↓' : ''}
                  </span>
                </div>
              );
            })}
        </div>
        <button
          type="button"
          className={`${styles.edgeBtn} ${styles.edgeRight}`}
          onClick={handleAddColumnRight}
          disabled={!canAddRight}
          aria-label="Spalte rechts anfügen"
          title={
            canAddRight
              ? 'Spalte rechts anfügen (auto-mirror)'
              : `Komposit-Limit ${TILES_MAX_COMPOSITE_PX} px erreicht — Eingangskachel verkleinern oder Grid kleiner halten`
          }
        >
          ▶
        </button>
        <button
          type="button"
          className={`${styles.edgeBtn} ${styles.edgeBottom}`}
          onClick={handleAddRowBottom}
          disabled={!canAddBottom}
          aria-label="Reihe unten anfügen"
          title={
            canAddBottom
              ? 'Reihe unten anfügen (auto-mirror)'
              : `Komposit-Limit ${TILES_MAX_COMPOSITE_PX} px erreicht — Eingangskachel verkleinern oder Grid kleiner halten`
          }
        >
          ▼
        </button>
        <button
          type="button"
          className={`${styles.edgeBtn} ${styles.edgeCorner}`}
          onClick={handleAddCorner}
          disabled={!canAddCorner}
          aria-label="Eck-Zelle unten-rechts anfügen"
          title={
            canAddCorner
              ? 'Eck-Zelle unten-rechts (Reihe + Spalte + Ecke)'
              : `Komposit-Limit ${TILES_MAX_COMPOSITE_PX} px erreicht`
          }
        >
          ↘
        </button>
      </div>
      </div>
    </div>
  );
}
