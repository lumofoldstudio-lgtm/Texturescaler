// Vitest-Config für das TextureScaler-Frontend.
//
// - ``environment: 'jsdom'`` ist Pflicht für Komponenten-Tests
//   (Testing-Library braucht ``document``); pure-Function-Tests
//   funktionieren in jsdom genauso wie in node, also einheitlich.
// - ``setupFiles`` zieht ``@testing-library/jest-dom``-Matcher (z. B.
//   ``toBeInTheDocument``) in alle Tests; sonst müsste jede Datei das
//   selbst importieren.
// - Coverage-Schwelle bleibt weg; Provider auf ``v8`` gepinnt, damit ``npm test -- --coverage``
//   ohne weitere Setup-Schritte funktioniert.
//
// CSS-Module-Importe (z. B. ``import styles from './X.module.css'``)
// werden von Vitest per Default als Identity-Proxy gemockt — wir
// brauchen kein eigenes Mocking.

import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./vitest.setup.ts'],
    css: false,
    coverage: {
      provider: 'v8',
      reporter: ['text', 'html'],
    },
  },
});
