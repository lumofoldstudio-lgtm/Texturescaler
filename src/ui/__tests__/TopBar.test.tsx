// TopBar-Tests — verifizieren die Modus-Tab-Reihenfolge.
//
// Die Tab-Reihenfolge stammt aus dem ``MODES``-Array; die HelpHint-Trigger (Text ``?``) werden
// rausgefiltert.

import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';

import { TopBar } from '../TopBar';

afterEach(() => {
  cleanup();
});

describe('TopBar — Modus-Reihenfolge', () => {
  it('zeigt die Tabs in der Reihenfolge (Kacheln Q vor Kacheln KI vor Nahtlos KI)', () => {
    render(<TopBar />);
    const list = screen.getByRole('list', { name: 'Workflow-Modus' });
    const labels = within(list)
      .getAllByRole('button')
      .map((b) => b.textContent)
      .filter((t) => t !== '?');
    expect(labels).toEqual([
      'Bibliothek',
      'Kacheln (Q)',
      'Kacheln (KI)',
      'Nahtlos (KI)',
      'Generieren (Q)',
    ]);
  });
});
