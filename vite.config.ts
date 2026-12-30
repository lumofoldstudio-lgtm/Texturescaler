import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// Vite-Konfiguration.
//
// - ``strictPort: true`` — wenn 5173 belegt ist, soll Vite **abbrechen**, nicht stillschweigend
//   auf 5174 ausweichen; sonst klafft das Backend-CORS-Allowlist auseinander.
// - ``host: '127.0.0.1'`` — bewusst kein ``localhost``-Wildcard und kein
//   ``0.0.0.0``; das Backend ist ohnehin nur auf 127.0.0.1 erreichbar.
// - ``clearScreen: false`` — wir wollen Backend- und Vite-Logs gleichzeitig lesen können.
// - ``envPrefix`` — neben ``VITE_*`` auch ``TAURI_*``, damit Tauri-Dev-
//   Variablen (z. B. ``TAURI_DEBUG``) im Frontend sichtbar sind.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    host: '127.0.0.1',
    // Windows-Fix: Vites File-Watcher darf das Cargo-Build-Verzeichnis
    // nicht berühren. Sonst stolpert er über von ``cargo`` während
    // des Builds gelockte ``.exe``-Build-Skripte und crasht mit
    // ``EBUSY: resource busy or locked``. Treiber: ``tauri-plugin-opener``
    // brachte beim ersten ``tauri:dev`` 40+ neue Crates mit, die alle
    // ein build_script_build.exe in target/debug/build/ ablegen.
    watch: {
      ignored: [
        '**/src-tauri/target/**',
        '**/src-tauri/gen/**',
      ],
    },
  },
  clearScreen: false,
  envPrefix: ['VITE_', 'TAURI_'],
});
