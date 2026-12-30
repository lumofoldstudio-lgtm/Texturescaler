// ScoreBadge-Smoke.

import { describe, expect, it } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

import { ScoreBadge } from '../ScoreBadge';

afterEach(() => cleanup());

describe('ScoreBadge', () => {
  it('rendert Such-Variante mit gerundetem Prozentwert', () => {
    render(<ScoreBadge kind="search" pct={87.6} />);
    expect(screen.getByTestId('score-badge-search')).toHaveTextContent('88 %');
  });

  it('rendert Cluster-Variante mit eigenem data-testid', () => {
    render(<ScoreBadge kind="cluster" pct={100} />);
    expect(screen.getByTestId('score-badge-cluster')).toHaveTextContent('100 %');
  });

  it('aria-label unterscheidet die Variante', () => {
    render(
      <>
        <ScoreBadge kind="search" pct={50} />
        <ScoreBadge kind="cluster" pct={50} />
      </>,
    );
    expect(screen.getByLabelText(/Such-Treffer: 50/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Cluster-Match: 50/)).toBeInTheDocument();
  });
});
