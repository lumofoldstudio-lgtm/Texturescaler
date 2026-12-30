import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
// Inter Tight als Brand-Font (Wortmarke + TopBar-Tabs). ``@fontsource``
// bundlet die WOFF2-Dateien lokal — Tauri-Build läuft offline, kein
// Google-Fonts-Request im Production-Build.
import '@fontsource/inter-tight/400.css';
import '@fontsource/inter-tight/500.css';
import '@fontsource/inter-tight/700.css';
import { AppShell } from './ui/AppShell';
import './styles/tokens.css';

const root = document.getElementById('root');
if (root === null) {
  throw new Error('root element fehlt in index.html');
}
createRoot(root).render(
  <StrictMode>
    <AppShell />
  </StrictMode>,
);
