// frontend/src/components/benchmark/NarrativeChart.test.jsx
import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import NarrativeChart from './NarrativeChart';

const makeIters = (n, opts = {}) =>
  Array.from({ length: n }, (_, i) => ({
    iteration: i + 1,
    pool_avg: 2.0 + i * 0.05,
    pool_max: 2.1 + i * 0.05,
    pool_max_delta: i === 5 ? 0.15 : 0.02,
    mode: i < 5 ? 'GA' : 'EXPLOIT',
    no_improvement_counter: i < 5 ? i : 0,
    dup_ratio: 0.1 + i * 0.01,
    exploit_yield: i >= 5 ? 0.5 : null,
    mutation_prob: 0.3 + i * 0.01,
    elite_frac: 0.2,
    duration_s: 10,
    ...opts,
  }));

describe('NarrativeChart', () => {
  it('renders without crashing with valid data', () => {
    const { container } = render(<NarrativeChart iterations={makeIters(10)} />);
    expect(container.querySelector('.narrative-chart')).toBeTruthy();
  });

  it('shows placeholder with < 2 iterations', () => {
    render(<NarrativeChart iterations={makeIters(1)} />);
    expect(screen.getByText(/not enough data/i)).toBeTruthy();
  });

  it('renders without mode bands when mode is absent', () => {
    const iters = makeIters(10).map(({ mode, ...rest }) => rest);
    const { container } = render(<NarrativeChart iterations={iters} />);
    expect(container.querySelector('.narrative-chart')).toBeTruthy();
  });

  it('renders sparklines for available tier 1 params', () => {
    const { container } = render(<NarrativeChart iterations={makeIters(10)} />);
    // Should have sparkline containers for NI, Δ, Dup (at minimum)
    const sparklines = container.querySelectorAll('.narrative-sparkline');
    expect(sparklines.length).toBeGreaterThanOrEqual(3);
  });

  it('shows Tier 2 toggle buttons', () => {
    render(<NarrativeChart iterations={makeIters(10)} />);
    expect(screen.getByText('Mut')).toBeTruthy();
  });

  it('renders chart with mode change data without crashing', () => {
    // Event marker rendering depends on Recharts SVG internals which jsdom
    // doesn't fully support. Event detection logic is tested in narrativeParams.test.js.
    // Here we verify the chart renders without errors when mode changes exist.
    const iters = makeIters(10); // GA->EXPLOIT at iter 6
    const { container } = render(<NarrativeChart iterations={iters} />);
    const chart = container.querySelector('.narrative-chart');
    expect(chart).toBeTruthy();
    // Title should still be present
    expect(screen.getByText('Run Narrative')).toBeTruthy();
  });

  it('handles empty iterations gracefully', () => {
    render(<NarrativeChart iterations={[]} />);
    expect(screen.getByText(/not enough data/i)).toBeTruthy();
  });

  it('handles null iterations gracefully', () => {
    render(<NarrativeChart iterations={null} />);
    expect(screen.getByText(/not enough data/i)).toBeTruthy();
  });

  it('tier 2 toggle buttons start as inactive', () => {
    const { container } = render(<NarrativeChart iterations={makeIters(10)} />);
    const toggles = container.querySelectorAll('.narrative-toggle');
    expect(toggles.length).toBeGreaterThanOrEqual(1);
    // None should be active by default
    const activeToggles = container.querySelectorAll('.narrative-toggle.active');
    expect(activeToggles.length).toBe(0);
  });

  it('clicking tier 2 toggle activates it', () => {
    const { container } = render(<NarrativeChart iterations={makeIters(10)} />);
    const mutBtn = screen.getByText('Mut');
    fireEvent.click(mutBtn);
    expect(mutBtn.classList.contains('active')).toBe(true);
  });
});
