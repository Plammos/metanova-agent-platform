// frontend/src/utils/narrativeParams.js

// Re-export MODE_COLORS from AnalyticsCharts for single source of truth
export { MODE_COLORS } from '../components/benchmark/AnalyticsCharts';

/**
 * Registry of all known iteration parameters with tier, label, and color.
 * Detection is by field presence in iteration data, NOT by miner version.
 * Unknown fields from extra_metrics auto-populate as Tier 3.
 */
export const PARAM_REGISTRY = {
  // Tier 1 — always visible if present (narrative drivers)
  no_improvement_counter: { tier: 1, label: 'NI',    color: '#f59e0b' },
  pool_max_delta:         { tier: 1, label: '\u0394',     color: '#22c55e' },
  dup_ratio:              { tier: 1, label: 'Dup',   color: '#ef4444' },
  exploit_yield:          { tier: 1, label: 'Yld',   color: '#3b82f6' },

  // Tier 2 — toggle on/off (mutation & exploration controls)
  mutation_prob:       { tier: 2, label: 'Mut',   color: '#a78bfa' },
  elite_frac:          { tier: 2, label: 'Elite', color: '#fb923c' },
  exploitability:      { tier: 2, label: 'Expl',  color: '#06b6d4' },
  reinforce_intensity: { tier: 2, label: 'Reinf', color: '#ec4899' },

  // Tier 2 — C-series DJA params
  pop_a:             { tier: 2, label: 'PopA',  color: '#6366f1' },
  pop_b:             { tier: 2, label: 'PopB',  color: '#8b5cf6' },
  dja_ratio:         { tier: 2, label: 'DJA%',  color: '#14b8a6' },
  pool_size:         { tier: 1, label: 'Pool',  color: '#06b6d4' },

  // Tier 3 — collapse/advanced
  sim_decay_factor:  { tier: 3, label: 'SimD',  color: '#64748b' },
  cooldown_entries:  { tier: 3, label: 'Cool',  color: '#78716c' },
  tabu_size:         { tier: 3, label: 'Tabu',  color: '#a3a3a3' },
  surrogate_r2:      { tier: 3, label: 'R\u00b2',    color: '#0ea5e9' },
  scaffold_diversity:{ tier: 3, label: 'Scaff', color: '#84cc16' },
  novelty_ratio:     { tier: 3, label: 'Nov',   color: '#f472b6' },
};

const AUTO_COLORS = [
  '#8b5cf6', '#14b8a6', '#f43f5e', '#eab308', '#6366f1',
  '#0ea5e9', '#d946ef', '#84cc16', '#f97316', '#64748b',
];

// Fields that are NOT params (already displayed elsewhere)
const SKIP_FIELDS = new Set([
  'iteration', 'pool_avg', 'pool_max', 'pool_entropy', 'duration_s',
  'gen_time_s', 'score_time_s', 'total_time_s', 'mol_generated',
  'mol_scored', 'mol_seen_before', 'dup_percent', 'mode',
  'target_avg', 'antitarget_avg', 'pool_max_flat', 'pool_max_ni',
  'synthon_sim', 'exploit_composite_avg', 'exploit_morgan_avg',
  'exploit_fcfp_avg', 'exploit_stage1_count', 'surrogate_filtered',
  'budget_pct', 'isim_diversity', 'phase',
]);

/**
 * Scan iterations and return available params grouped by tier.
 * Unknown numeric fields from extra_metrics become Tier 3 automatically.
 */
export function getAvailableParams(iterations) {
  const found = new Map(); // key → values[]
  let autoColorIdx = 0;

  for (const it of iterations) {
    // Check known param fields
    for (const key of Object.keys(PARAM_REGISTRY)) {
      const val = it[key];
      if (val != null && typeof val === 'number') {
        if (!found.has(key)) found.set(key, []);
        found.get(key).push(val);
      }
    }

    // Check extra_metrics and fp_extra for unknown fields
    for (const field of ['extra_metrics', 'fp_extra']) {
      let obj = it[field];
      if (typeof obj === 'string') {
        try { obj = JSON.parse(obj); } catch { obj = null; }
      }
      if (obj && typeof obj === 'object') {
        for (const [key, val] of Object.entries(obj)) {
          if (SKIP_FIELDS.has(key) || PARAM_REGISTRY[key]) continue;
          if (typeof val === 'number') {
            if (!found.has(key)) found.set(key, []);
            found.get(key).push(val);
          }
        }
      }
    }
  }

  const tier1 = [], tier2 = [], tier3 = [];

  for (const [key, values] of found) {
    // Skip fields that are constant zero (no useful information)
    const allZero = values.every(v => v === 0);
    const maxVal = Math.max(...values);
    const minVal = Math.min(...values);
    if (allZero || (maxVal === minVal && maxVal === 0)) continue;

    const reg = PARAM_REGISTRY[key];
    const entry = reg
      ? { key, ...reg }
      : { key, tier: 3, label: key.replace(/_/g, ' ').slice(0, 8), color: AUTO_COLORS[autoColorIdx++ % AUTO_COLORS.length] };

    if (entry.tier === 1) tier1.push(entry);
    else if (entry.tier === 2) tier2.push(entry);
    else tier3.push(entry);
  }

  return { tier1, tier2, tier3 };
}

/**
 * Detect narrative events: mode changes, score jumps, plateaus, elite shifts.
 */
export function detectEvents(iterations) {
  const events = [];

  for (let i = 0; i < iterations.length; i++) {
    const it = iterations[i];
    const prev = iterations[i - 1];

    // Mode change
    if (prev && it.mode && prev.mode && it.mode !== prev.mode) {
      events.push({ type: 'mode_change', iteration: it.iteration, label: it.mode, color: '#ffffff' });
    }

    // Score jump
    if (it.pool_max_delta != null && it.pool_max_delta > 0.1) {
      events.push({ type: 'score_jump', iteration: it.iteration, label: `+${it.pool_max_delta.toFixed(2)}`, color: '#22c55e' });
    }

    // Plateau
    if (it.no_improvement_counter != null && it.no_improvement_counter > 8) {
      events.push({ type: 'plateau', iteration: it.iteration, label: `NI=${it.no_improvement_counter}`, color: '#ef4444' });
    }

    // Elite shift
    if (it.elite_sig_changed === true) {
      events.push({ type: 'elite_shift', iteration: it.iteration, label: 'Elite Shift', color: '#eab308' });
    }
  }

  return events;
}

/**
 * Mode-specific params for the iterations table Params column.
 */
const PARAMS_BY_MODE = {
  GA:          ['mutation_prob', 'elite_frac'],
  SYNTHON:     ['mutation_prob', 'scaffold_diversity'],
  EXPLOIT:     ['exploit_yield', 'exploitability'],
  ESCAPE:      ['mutation_prob', 'novelty_ratio'],
  BROAD_RESET: ['mutation_prob', 'elite_frac'],
  SURROGATE:   ['surrogate_r2', 'budget_util'],
  SIMILARITY:  ['mutation_prob', 'elite_frac'],
  // C-series DJA modes
  'DJA+TABU':  ['pop_a', 'pop_b', 'dja_ratio', 'mutation_prob'],
  'DPEX_DJA':  ['pop_a', 'pop_b', 'dja_ratio', 'mutation_prob'],
  'FAISS+TABU':['pop_a', 'pop_b', 'dja_ratio', 'mutation_prob'],
  INIT:        [],
  FILTER:      ['mutation_prob', 'elite_frac'],
  FINAL:       ['mutation_prob', 'elite_frac'],
};

export function getParamsByMode(mode) {
  return PARAMS_BY_MODE[mode] || PARAMS_BY_MODE.GA;
}
