// ClusterDivider-Smoke.

import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

import { ClusterDivider } from '../ClusterDivider';

afterEach(() => cleanup());

describe('ClusterDivider', () => {
  it('rendert das Label aus den Props', () => {
    render(<ClusterDivider label="Cluster 1: 3 Treffer" clusterId={0} />);
    expect(screen.getByText('Cluster 1: 3 Treffer')).toBeInTheDocument();
  });

  it('uebergibt clusterId als data-Attribut', () => {
    const { container } = render(
      <ClusterDivider label="Singletons: 5" clusterId={-1} />,
    );
    const root = container.querySelector('[data-cluster-id]');
    expect(root?.getAttribute('data-cluster-id')).toBe('-1');
  });
});
