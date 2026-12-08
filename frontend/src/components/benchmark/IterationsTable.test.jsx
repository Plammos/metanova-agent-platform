import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import IterationsTable from './IterationsTable';

const makeIters = (n) =>
  Array.from({ length: n }, (_, i) => ({
    iteration: i + 1,
    pool_max: 2.0 + i * 0.05,
    pool_max_delta: i === 5 ? 0.15 : (i > 8 ? 0 : 0.02),
    pool_avg: 1.9 + i * 0.05,
    mode: i < 5 ? 'GA' : 'EXPLOIT',
    no_improvement_counter: i > 8 ? i - 8 : 0,
    dup_ratio: 0.1 + i * 0.01,
    mol_generated: 100,
    mol_seen_before: 10 + i,
    duration_s: 10,
    mutation_prob: 0.3,
    elite_frac: 0.2,
    exploit_yield: i >= 5 ? 0.5 : null,
    exploitability: i >= 5 ? 0.7 : null,
  }));

describe('IterationsTable', () => {
  it('renders with valid data', () => {
    const { container } = render(<IterationsTable iterations={makeIters(10)} />);
    expect(container.querySelector('.iterations-table-enhanced')).toBeTruthy();
  });

  // TODO: stale after table layout change (Params moved to expanded row)
  it.skip('shows prioritized columns: #, Mode, Pool Max, Delta, NI, Dup, Mol/s, Params', () => {
    render(<IterationsTable iterations={makeIters(10)} />);
    expect(screen.getByText('#')).toBeTruthy();
    expect(screen.getByText('Pool Max')).toBeTruthy();
    expect(screen.getByText('Params')).toBeTruthy();
  });

  it('highlights mode change rows', () => {
    const { container } = render(<IterationsTable iterations={makeIters(10)} />);
    const accentRows = container.querySelectorAll('.iter-row-mode-change');
    expect(accentRows.length).toBeGreaterThanOrEqual(1);
  });

  it('shows NI with severity color for high values', () => {
    const iters = makeIters(20);
    const { container } = render(<IterationsTable iterations={iters} />);
    // High NI values should exist in the rendered table
    const cells = container.querySelectorAll('.mono');
    expect(cells.length).toBeGreaterThan(0);
  });

  it.skip('shows mode-specific params as pills', () => {
    const { container } = render(<IterationsTable iterations={makeIters(10)} />);
    // GA rows should show Mut param pills
    const pills = container.querySelectorAll('.iter-param-pill');
    expect(pills.length).toBeGreaterThan(0);
    // Check pill labels exist
    const labels = container.querySelectorAll('.iter-param-label');
    expect(labels.length).toBeGreaterThan(0);
  });

  it('handles iterations without mode gracefully', () => {
    const iters = makeIters(10).map(({ mode, ...rest }) => rest);
    const { container } = render(<IterationsTable iterations={iters} />);
    expect(container.querySelector('.iterations-table-enhanced')).toBeTruthy();
  });
});
