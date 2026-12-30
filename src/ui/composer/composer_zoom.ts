// Composer-eigene Zoom-Helfer (Konstanten + Pure-Funktionen).
//
// Bewusst eigene Datei statt Wiederverwendung von ``WHEEL_ZOOM_STEP``
// aus ``src/lib/preview_transform.ts``: die globale Konstante (1.1)
// steuert drei Preview-Canvases mit deutlich anderem Zoom-Bedarf.
// Der Composer-Crop arbeitet im Sub-cm-Bereich und braucht einen
// merklich feineren Wheel-Step, damit der User pixelgenaue Crops
// einstellen kann, ohne die Maus mehrfach drehen zu müssen.
//
// Pure: keine DOM-Refs, kein Store-Zugriff. Liegt zwar unter
// ``src/ui/composer/``, ist aber inhaltlich Mathematik (kein React/
// kein JSX) — Tests laufen ohne Render-Setup.
//
// Import-Regel: keine Imports — reine Math-Helfer.

/** Wheel-Step-Faktor pro Maus-Klick-Notch (``deltaY = ±100``).
 *
 * 1.03 ⇒ pro Klick ~3 % Zoom-Änderung. Sichtbar feiner als die
 * Preview-Konstante (1.1 = 10 %). Bei Trackpad-Events (``deltaY ≈ ±4``)
 * skaliert die ``applyWheelDelta``-Formel automatisch sanfter mit. */
export const CROP_WHEEL_ZOOM_STEP = 1.03;

/** Berechnet den neuen Zoom aus dem aktuellen Zoom + Wheel-``deltaY``.
 *
 * Modell: jeder Maus-Klick liefert ``deltaY ≈ ±100``; ein Klick soll
 * den Zoom um ``step`` multiplizieren bzw. dividieren. Trackpads
 * liefern viele kleine ``deltaY``-Werte (~±4 pro Tick); die Formel
 * ``step^(-deltaY/100)`` macht beide Eingaben einheitlich:
 *
 *   - Maus-Klick rauf  (deltaY = -100) ⇒ Faktor = step^1   = step
 *   - Maus-Klick runter (deltaY = +100) ⇒ Faktor = step^-1  = 1/step
 *   - Trackpad-Tick rauf (deltaY = -4)  ⇒ Faktor = step^0.04 ≈ 1.0012
 *
 * Min/Max-Clamp passiert beim Aufrufer (CropCanvas/ComposerToolbar),
 * weil der erlaubte Bereich vom geladenen Sample + Viewport abhängt
 * und nicht hierher gehört.
 *
 * Edge-Case ``deltaY = 0``: Formel liefert ``step^0 = 1``, also
 * ``currentZoom`` unverändert — typischer Stillstand bei Trackpad-
 * Edge-Cases (z.B. Endpunkt einer Geste).
 */
export function applyWheelDelta(
  currentZoom: number,
  deltaY: number,
  step: number,
): number {
  return currentZoom * Math.pow(step, -deltaY / 100);
}

/** Mappt einen Slider-Wert ``∈ [0, 1]`` auf einen Zoom-Wert zwischen
 * ``minZoom`` und ``maxZoom`` mit log-Skala.
 *
 * Linear wäre im oberen Bereich unbedienbar — bei minZoom=0.1 und
 * maxZoom=50 würden ~98 % der Slider-Strecke Werte zwischen 25 und 50
 * abdecken. Log-Skala verteilt die Faktoren gleichmäßig (jeder
 * Slider-Schritt multipliziert den Zoom um denselben Faktor).
 *
 * Formel: ``zoom = minZoom * (maxZoom/minZoom)^slider``.
 */
export function sliderToZoom(
  slider: number,
  minZoom: number,
  maxZoom: number,
): number {
  if (minZoom <= 0 || maxZoom <= 0) return minZoom;
  if (maxZoom <= minZoom) return minZoom;
  const clamped = Math.max(0, Math.min(1, slider));
  return minZoom * Math.pow(maxZoom / minZoom, clamped);
}

/** Inverse zu :func:`sliderToZoom` — projiziert einen Zoom-Wert auf
 * die Slider-Position ``∈ [0, 1]``. Wird gebraucht, damit der Slider
 * den aktuellen Store-Wert visuell richtig anzeigt (Wheel-Zoom und
 * +/- Buttons bewegen die Slider-Position mit). */
export function zoomToSlider(
  zoom: number,
  minZoom: number,
  maxZoom: number,
): number {
  if (minZoom <= 0 || maxZoom <= 0) return 0;
  if (maxZoom <= minZoom) return 0;
  if (zoom <= minZoom) return 0;
  if (zoom >= maxZoom) return 1;
  return Math.log(zoom / minZoom) / Math.log(maxZoom / minZoom);
}
