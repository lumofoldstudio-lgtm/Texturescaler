// Snapshot-Tests für die sieben Pikto-Varianten.
//
// Snapshots fixieren die SVG-Pfade. Bei Geometrie-Änderung schlägt
// der Test an — Animationen sind reine CSS-Inline-Styles und damit
// Snapshot-stabil (keine Wall-Clock-Werte im Markup).
//
// Reduced-Motion: Vitest hat ``css: false`` in der Config, das echte
// Media-Query-Verhalten ist also nicht beobachtbar. Statt CSS-State
// prüfen wir nur, dass der ``ModePikto``-Wrapper die ``styles.pikto``-
// Klasse trägt — genau die ist das Anker-Selektor des Reduced-Motion-
// Overrides in Pictograms.module.css.

import { describe, expect, it } from 'vitest';
import { render } from '@testing-library/react';

import {
  ModePikto,
  Pikto1A,
  Pikto1B,
  Pikto1C,
  Pikto2A,
  Pikto2B,
  Pikto3A,
  Pikto3B,
  PiktoLib,
  PiktoFill,
  type PiktoMode,
  type PiktoVariant,
} from '../Pictograms';

describe('Pictograms — Snapshot pro Variante', () => {
  it('seamless-a (Pikto1A)', () => {
    const { container } = render(<Pikto1A />);
    expect(container.firstChild).toMatchSnapshot();
  });

  it('seamless-b (Pikto1B)', () => {
    const { container } = render(<Pikto1B />);
    expect(container.firstChild).toMatchSnapshot();
  });

  it('seamless-c (Pikto1C)', () => {
    const { container } = render(<Pikto1C />);
    expect(container.firstChild).toMatchSnapshot();
  });

  it('quilting-a (Pikto2A)', () => {
    const { container } = render(<Pikto2A />);
    expect(container.firstChild).toMatchSnapshot();
  });

  it('quilting-b (Pikto2B)', () => {
    const { container } = render(<Pikto2B />);
    expect(container.firstChild).toMatchSnapshot();
  });

  it('tile-a (Pikto3A)', () => {
    const { container } = render(<Pikto3A />);
    expect(container.firstChild).toMatchSnapshot();
  });

  it('tile-b (Pikto3B)', () => {
    const { container } = render(<Pikto3B />);
    expect(container.firstChild).toMatchSnapshot();
  });

  it('library-a (PiktoLib)', () => {
    const { container } = render(<PiktoLib />);
    expect(container.firstChild).toMatchSnapshot();
  });

  it('fill-a (PiktoFill)', () => {
    const { container } = render(<PiktoFill />);
    expect(container.firstChild).toMatchSnapshot();
  });
});

describe('ModePikto — Picker mappt (mode, variant) korrekt', () => {
  const cases: { mode: PiktoMode; variant: PiktoVariant }[] = [
    { mode: 'seamless', variant: 'a' },
    { mode: 'seamless', variant: 'b' },
    { mode: 'seamless', variant: 'c' },
    { mode: 'quilting', variant: 'a' },
    { mode: 'quilting', variant: 'b' },
    { mode: 'tile', variant: 'a' },
    { mode: 'tile', variant: 'b' },
    { mode: 'library', variant: 'a' },
    { mode: 'fill', variant: 'a' },
  ];

  it.each(cases)('rendert SVG fuer mode=$mode variant=$variant', ({ mode, variant }) => {
    const { container } = render(<ModePikto mode={mode} variant={variant} />);
    const svg = container.querySelector('svg');
    expect(svg).not.toBeNull();
    // ``styles.pikto`` (CSS-Modules-Identity-Proxy liefert ``'pikto'``)
    // muss am SVG-Root hängen — das ist der Reduced-Motion-Anker.
    expect(svg?.getAttribute('class')).toMatch(/pikto/);
  });

  it('faellt bei unbekannter Variante auf seamless-a zurueck', () => {
    // ``variant`` ist typisiert, daher Cast — wir simulieren hier
    // einen künftig hinzugefügten Wert, der noch nicht im MAP ist.
    const { container } = render(
      <ModePikto mode={'seamless' as PiktoMode} variant={'z' as PiktoVariant} />,
    );
    const { container: fallback } = render(<Pikto1A />);
    // Beide SVGs müssen identisches Markup haben (ignoriere class-Wrapper).
    expect(container.querySelector('svg')?.innerHTML).toBe(
      fallback.querySelector('svg')?.innerHTML,
    );
  });
});
