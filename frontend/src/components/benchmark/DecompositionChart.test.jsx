// frontend/src/components/benchmark/DecompositionChart.test.jsx
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import DecompositionChart from './DecompositionChart';

const makeIters = (n) =>
  Array.from({ length: n }, (_, i) => ({
    iteration: i + 1,
    pool_max: 2.0 + i * 0.05,
    target_avg: 3.5 + i * 0.02,
    antitarget_avg: 0.7 + i * 0.005,
  }));

describe('DecompositionChart', () => {
  it('renders with valid target/antitarget data', () => {
    const { container } = render(<DecompositionChart iterations={makeIters(10)} />);
    expect(container.querySelector('.decomposition-chart')).toBeTruthy();
  });

  it('returns null when target_avg is missing', () => {
    const iters = makeIters(10).map(({ target_avg, antitarget_avg, ...rest }) => rest);
    const { container } = render(<DecompositionChart iterations={iters} />);
    expect(container.querySelector('.decomposition-chart')).toBeNull();
  });

  it('renders hidden div with fewer than 3 data points', () => {
    const { container } = render(<DecompositionChart iterations={makeIters(2)} />);
    const el = container.querySelector('.decomposition-chart');
    expect(el).toBeTruthy();
    expect(el.style.display).toBe('none');
  });

  it('shows diagnosis text', () => {
    render(<DecompositionChart iterations={makeIters(20)} />);
    // Should detect some pattern
    const diag = screen.queryByTestId('decomposition-diagnosis');
    expect(diag).toBeTruthy();
  });
});
