// LibraryContextMenu: die drei flachen Aktionen rufen die richtigen Ziele mit dem echten absoluten
// Pfad; Escape/Aussenklick schließen.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { LibraryContextMenu } from '../LibraryContextMenu';
import { openInSystemViewer, revealInExplorer } from '../../../lib/system_opener';

vi.mock('../../../lib/system_opener', () => ({
  openInSystemViewer: vi.fn(async () => {}),
  revealInExplorer: vi.fn(async () => {}),
}));

const PATH = 'C:\\lib\\marmor_60x60.png';
let writeText: ReturnType<typeof vi.fn>;

beforeEach(() => {
  writeText = vi.fn(async () => {});
  Object.defineProperty(navigator, 'clipboard', {
    value: { writeText },
    configurable: true,
  });
  vi.mocked(openInSystemViewer).mockClear();
  vi.mocked(revealInExplorer).mockClear();
});

afterEach(cleanup);

function renderMenu() {
  const onClose = vi.fn();
  render(
    <LibraryContextMenu x={40} y={60} absolutePath={PATH} onClose={onClose} />,
  );
  return { onClose };
}

describe('LibraryContextMenu', () => {
  it('„Pfad kopieren" legt den echten absoluten Pfad in die Zwischenablage', () => {
    const { onClose } = renderMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: /Pfad kopieren/i }));
    expect(writeText).toHaveBeenCalledWith(PATH);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('„Im Explorer anzeigen" ruft revealInExplorer mit dem Pfad', () => {
    const { onClose } = renderMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: /Im Explorer anzeigen/i }));
    expect(revealInExplorer).toHaveBeenCalledWith(PATH);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('„Im Systembetrachter öffnen" ruft openInSystemViewer mit dem Pfad', () => {
    const { onClose } = renderMenu();
    fireEvent.click(
      screen.getByRole('menuitem', { name: /Im Systembetrachter öffnen/i }),
    );
    expect(openInSystemViewer).toHaveBeenCalledWith(PATH);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('Escape schliesst das Menue', () => {
    const { onClose } = renderMenu();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('Klick ausserhalb schliesst das Menue', () => {
    const { onClose } = renderMenu();
    fireEvent.mouseDown(document.body);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
