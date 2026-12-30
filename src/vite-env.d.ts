/// <reference types="vite/client" />

// Eigene Erweiterungen für ``import.meta.env``. ``VITE_BACKEND_PORT`` ist der Dev-Override für den
// Backend-Port — wird nur fürs reine Browser-Dev gebraucht (vor Tauri-Bootstrap). ``string |
// undefined``, weil Vite alle ``VITE_*``-Variablen als String exponiert und sie nicht gesetzt sein
// müssen.
interface ImportMetaEnv {
  readonly VITE_BACKEND_PORT?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
