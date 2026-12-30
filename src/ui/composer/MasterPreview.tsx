// Voll­breite Vorschau der zuletzt vom ``/compose``-Endpoint generierten Master-Kachel: Header mit
// „Nahtlos prüfen"-Toggle + Download-Link, darunter die Einzel-Vorschau bzw. (Toggle an) eine
// 2×2-Kachelung, darunter die Meta-Zeile.
//
// Das alte Grid-Interface (MasterTilingPreview mit Presets/Pfeilen/ Frei-Modus) ist raus. Vorbild
// ist die „Nahtlos prüfen"-Logik der Bibliothek-DetailPane: ein Toggle schaltet zwischen
// Einzel-``<img>`` und einem ``background-repeat: repeat``-Div.
//
// Entkopplung: der „In Generieren übernehmen"-Adopt-Button ist raus — Composer und Generieren sind
// unabhängige Module. Ein User, der den Composer-Master in Generieren wieder einsetzen will,
// lae:dt die heruntergeladene PNG dort regulär.
//
// ``resolveServerUrl`` ist async (Tauri-Port-Probe), deshalb läuft
// der Download-Link über einen ``useEffect`` mit lokalem State; ohne
// ``await`` landet sonst ``[object Promise]`` im ``href``.
//
// Import-Regel: ``ui → state, ui, lib``.

import { useEffect, useState } from 'react';

import { resolveServerUrl } from '../../api/client';
import {
  useComposerComposeStatus,
  useComposerCurrentMaster,
} from '../../state/composerStore';

import styles from './MasterPreview.module.css';

export function MasterPreview() {
  const master = useComposerCurrentMaster();
  const composeStatus = useComposerComposeStatus();
  const [downloadHref, setDownloadHref] = useState<string | null>(null);
  // Lokaler Anzeige-State, 1:1 wie in DetailPane.tsx (Bibliothek). Bewusst KEIN composerStore: der
  // Toggle ist ein reines Anzeige-Detail und soll Restart NICHT überleben.
  const [tilingMode, setTilingMode] = useState(false);

  // Master-URL über ``resolveServerUrl`` auflösen, sobald ein Master da ist (oder wechselt). Bei
  // Master-Wechsel wird der alte ``href`` sofort auf ``null`` gesetzt, damit der Download-Link
  // nicht kurz auf die alte URL zeigt.
  useEffect(() => {
    if (master === null) {
      setDownloadHref(null);
      return;
    }
    let cancelled = false;
    setDownloadHref(null);
    void resolveServerUrl(master.url).then((absUrl) => {
      if (!cancelled) setDownloadHref(absUrl);
    });
    return () => {
      cancelled = true;
    };
  }, [master]);

  const isRunning = composeStatus.kind === 'running';

  return (
    <div className={styles.pane} aria-busy={master === null && isRunning}>
      <div className={styles.header}>
        <span className={styles.title}>Master-Vorschau</span>
        <button
          type="button"
          className={[
            styles.toggle,
            tilingMode ? styles.toggleActive : '',
          ]
            .filter(Boolean)
            .join(' ')}
          onClick={() => setTilingMode((v) => !v)}
          disabled={master === null}
          title="2×2-Kachelung einblenden — sichtbare Nähte verraten nicht-nahtlose Texturen"
          aria-pressed={tilingMode}
        >
          Nahtlos prüfen
        </button>
        <div className={styles.headerRight}>
          {master !== null && downloadHref !== null && (
            <a
              href={downloadHref}
              download={`master-${master.masterId.slice(0, 8)}.png`}
              className={styles.downloadLink}
              title="Master-Kachel als PNG speichern"
            >
              Master-Kachel herunterladen
            </a>
          )}
        </div>
      </div>

      {master === null ? (
        <div className={styles.body}>
          <p className={styles.empty}>
            {isRunning
              ? 'Komponiere Master…'
              : 'Noch keine Master generiert. „Komponieren" oben rechts startet den Roundtrip.'}
          </p>
        </div>
      ) : (
        <div className={styles.body}>
          <div className={styles.stage}>
            {tilingMode ? (
              <div
                className={styles.tiled}
                style={{
                  backgroundImage: `url(${master.previewObjectUrl})`,
                  backgroundRepeat: 'repeat',
                  backgroundSize: '50% 50%',
                }}
                role="img"
                aria-label={`Master ${master.masterCm} cm (2×2 Kachelung)`}
              />
            ) : (
              <div className={styles.imgWrap}>
                <img
                  src={master.previewObjectUrl}
                  alt={`Master ${master.masterCm} cm`}
                  className={styles.img}
                />
                <span className={styles.badge}>
                  {master.masterCm} cm · {master.masterSizePx}px
                </span>
              </div>
            )}
          </div>
          <div className={styles.meta}>
            <div>Quelle: {master.sourceFilename}</div>
            <div>
              Crop: {master.cropRect.size}×{master.cropRect.size} px @ (
              {master.cropRect.x}, {master.cropRect.y})
            </div>
            <div className={styles.timestamp}>{master.createdAt}</div>
          </div>
        </div>
      )}
    </div>
  );
}
