// frontend/src/utils/narrativeParams.test.js
import { describe, it, expect } from 'vitest';
import {
  PARAM_REGISTRY,
  MODE_COLORS,
  getAvailableParams,
  detectEvents,
  getParamsByMode,
} from './narrativeParams';

describe('PARAM_REGISTRY', () => {
  it('has tier 1-3 params with label and color', () => {
    const tiers = new Set(Object.values(PARAM_REGISTRY).map(p => p.tier));
    expect(tiers).toContain(1);
    expect(tiers).toContain(2);
    expect(tiers).toContain(3);
    for (const p of Object.values(PARAM_REGISTRY)) {
      expect(p).toHaveProperty('label');
      expect(p).toHaveProperty('color');
      expect([1, 2, 3]).toContain(p.tier);
    }
  });
});

describe('getAvailableParams', () => {
  it('returns only params present in iterations', () => {
    const iters = [
      { no_improvement_counter: 3, dup_ratio: 0.1, mutation_prob: 0.3 },
      { no_improvement_counter: 5, dup_ratio: 0.2, mutation_prob: 0.4 },
    ];
    const result = getAvailableParams(iters);
    expect(result.tier1.map(p => p.key)).toContain('no_improvement_counter');
    expect(result.tier1.map(p => p.key)).toContain('dup_ratio');
    expect(result.tier2.map(p => p.key)).toContain('mutation_prob');
    // exploit_yield not present → not returned
    expect(result.tier1.map(p => p.key)).not.toContain('exploit_yield');
  });

  it('excludes params that are constant zero', () => {
    const iters = [
      { no_improvement_counter: 3, mutation_prob: 0.0, elite_frac: 0.0 },
      { no_improvement_counter: 5, mutation_prob: 0.0, elite_frac: 0.0 },
    ];
    const result = getAvailableParams(iters);
    expect(result.tier1.map(p => p.key)).toContain('no_improvement_counter');
    expect(result.tier2.map(p => p.key)).not.toContain('mutation_prob');
    expect(result.tier2.map(p => p.key)).not.toContain('elite_frac');
  });

  it('puts unknown extra_metrics fields in tier 3', () => {
    const iters = [
      { extra_metrics: '{"new_field": 0.5}' },
      { extra_metrics: '{"new_field": 0.8}' },
    ];
    const result = getAvailableParams(iters);
    expect(result.tier3.map(p => p.key)).toContain('new_field');
  });

  it('returns empty tiers for iterations without params', () => {
    const iters = [{ iteration: 1, pool_avg: 2.0 }];
    const result = getAvailableParams(iters);
    expect(result.tier1).toHaveLength(0);
    expect(result.tier2).toHaveLength(0);
  });
});

describe('detectEvents', () => {
  it('detects mode changes', () => {
    const iters = [
      { iteration: 1, mode: 'GA' },
      { iteration: 2, mode: 'GA' },
      { iteration: 3, mode: 'EXPLOIT' },
    ];
    const events = detectEvents(iters);
    const modeChanges = events.filter(e => e.type === 'mode_change');
    expect(modeChanges).toHaveLength(1);
    expect(modeChanges[0].iteration).toBe(3);
    expect(modeChanges[0].label).toBe('EXPLOIT');
  });

  it('detects score jumps (pool_max_delta > 0.1)', () => {
    const iters = [
      { iteration: 1, pool_max_delta: 0.05 },
      { iteration: 2, pool_max_delta: 0.15 },
    ];
    const events = detectEvents(iters);
    expect(events.find(e => e.type === 'score_jump')).toBeDefined();
    expect(events.find(e => e.type === 'score_jump').iteration).toBe(2);
  });

  it('detects plateau (NI > 8)', () => {
    const iters = [
      { iteration: 1, no_improvement_counter: 2 },
      { iteration: 2, no_improvement_counter: 9 },
    ];
    const events = detectEvents(iters);
    expect(events.find(e => e.type === 'plateau')).toBeDefined();
  });

  it('detects elite_sig_changed', () => {
    const iters = [
      { iteration: 1, elite_sig_changed: false },
      { iteration: 2, elite_sig_changed: true },
    ];
    const events = detectEvents(iters);
    expect(events.find(e => e.type === 'elite_shift')).toBeDefined();
  });

  it('returns empty for no-mode iterations', () => {
    const iters = [{ iteration: 1, pool_avg: 2.0 }];
    const events = detectEvents(iters);
    expect(events).toHaveLength(0);
  });
});

describe('getParamsByMode', () => {
  it('returns GA params for GA mode', () => {
    const params = getParamsByMode('GA');
    expect(params).toContain('mutation_prob');
    expect(params).toContain('elite_frac');
  });

  it('returns exploit params for EXPLOIT mode', () => {
    const params = getParamsByMode('EXPLOIT');
    expect(params).toContain('exploit_yield');
    expect(params).toContain('exploitability');
  });

  it('returns DJA params for DJA+TABU mode', () => {
    const params = getParamsByMode('DJA+TABU');
    expect(params).toContain('pop_a');
    expect(params).toContain('pop_b');
    expect(params).toContain('dja_ratio');
    expect(params).toContain('mutation_prob');
  });

  it('returns default for unknown mode', () => {
    const params = getParamsByMode('UNKNOWN_MODE');
    expect(params).toContain('mutation_prob');
    expect(params).toContain('elite_frac');
  });
});
