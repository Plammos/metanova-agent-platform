// Chart color palette — single source of truth
// Also defined as CSS variables (--chart-*) in index.css for CSS usage
export const CHART_COLORS = {
  green: '#22c55e',
  blue: '#3b82f6',
  orange: '#f97316',
  red: '#ef4444',
  cyan: '#06b6d4',
  yellow: '#eab308',
  purple: '#a78bfa',
  violet: '#8b5cf6',
  indigo: '#6366f1',
  lime: '#a3e635',
  amber: '#f59e0b',
  darkRed: '#dc2626',
  sky: '#38bdf8',
};

export const MODE_COLORS = {
  GA: CHART_COLORS.green,
  SYNTHON: CHART_COLORS.blue,
  EXPLOIT: CHART_COLORS.orange,
  ESCAPE: CHART_COLORS.red,
  BROAD_RESET: CHART_COLORS.darkRed,
  SIMILARITY: CHART_COLORS.yellow,
  FILTER: CHART_COLORS.purple,
  SURROGATE: CHART_COLORS.cyan,
  FINAL: CHART_COLORS.amber,
  INIT: CHART_COLORS.lime,
  DJA: CHART_COLORS.violet,
  DJA_TABU: CHART_COLORS.indigo,
  'DJA+TABU': CHART_COLORS.indigo,
  DPEX_DJA: CHART_COLORS.violet,
  'FAISS+TABU': CHART_COLORS.cyan,
};
