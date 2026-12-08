// frontend/src/components/benchmark/EfficiencyPanel.test.jsx
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import EfficiencyPanel from './EfficiencyPanel';

const makeIters = (n) =>
  Array.from({ length: n }, (_, i) => ({
    iteration: i + 1,
    gen_time_s: 3 + Math.random(),
    score_time_s: 7 + Math.random(),
    duration_s: 12 + Math.random(),
    mol_generated: 100,
    mol_seen_before: 15,
  }));

describe('EfficiencyPanel', () => {
  it('renders with valid timing data', () => {
    const { container } = render(<EfficiencyPanel iterations={makeIters(10)} />);
    expect(container.querySelector('.efficiency-panel')).toBeTruthy();
  });

  it('shows score dominance stat', () => {
    render(<EfficiencyPanel iterations={makeIters(10)} />);
    expect(screen.getByText(/score dominance/i)).toBeTruthy();
  });

  it('shows dup rate stat', () => {
    render(<EfficiencyPanel iterations={makeIters(10)} />);
    expect(screen.getByText(/dup rate/i)).toBeTruthy();
  });

  it('shows throughput stat', () => {
    render(<EfficiencyPanel iterations={makeIters(10)} />);
    expect(screen.getByText(/throughput/i)).toBeTruthy();
  });

  it('renders stacked bar when timing data present', () => {
    const { container } = render(<EfficiencyPanel iterations={makeIters(10)} />);
    expect(container.querySelector('.recharts-responsive-container')).toBeTruthy();
  });

  it('hides stacked bar when timing data absent', () => {
    const iters = makeIters(10).map(({ gen_time_s, score_time_s, ...rest }) => rest);
    const { container } = render(<EfficiencyPanel iterations={iters} />);
    expect(container.querySelector('.recharts-responsive-container')).toBeNull();
  });
});
