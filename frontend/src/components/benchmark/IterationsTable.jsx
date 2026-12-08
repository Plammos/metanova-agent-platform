// frontend/src/components/benchmark/IterationsTable.jsx
import { Fragment, useMemo, useRef, useState, useCallback } from 'react';
import { PARAM_REGISTRY } from '../../utils/narrativeParams';
import { MODE_COLORS, CHART_COLORS } from './AnalyticsCharts';

const ROW_HEIGHT = 38;
const VISIBLE_ROWS = 20;
const BUFFER = 10;

export default function IterationsTable({ iterations }) {
  const scrollRef = useRef(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [expandedRow, setExpandedRow] = useState(null);

  const hasMode = iterations?.some(it => it.mode);
  const C_SERIES_MODES = new Set(['DJA+TABU', 'DPEX_DJA', 'FAISS+TABU', 'INIT']);
  const isCseries = iterations?.some(it => C_SERIES_MODES.has(it.mode));

  // Flatten extra_metrics + fp_extra + compute deltas from actual values
  const flatIters = useMemo(() => {
    if (!iterations) return [];

    // Use mol_scored (GPU-processed) as primary metric, fallback to mol_generated
    // For X-series: mol_scored == mol_generated (both cumulative n_scored)
    // For C-series: mol_scored < mol_generated (pre-filtering removes candidates before GPU)
    const hasMolScored = iterations.some(it => it.mol_scored > 0);
    const molField = hasMolScored ? 'mol_scored' : 'mol_generated';
    const molVals = iterations.map(it => it[molField] || 0);
    const isCumulativeMol = molVals.length >= 2 && molVals.every((v, i) => i === 0 || v >= molVals[i - 1]);

    return iterations.map((it, i) => {
      let extra = it.extra_metrics;
      if (typeof extra === 'string') {
        try { extra = JSON.parse(extra); } catch { extra = null; }
      }
      let fpExtra = it.fp_extra;
      if (typeof fpExtra === 'string') {
        try { fpExtra = JSON.parse(fpExtra); } catch { fpExtra = null; }
      }
      const prev = iterations[i - 1];
      const deltaMax = (prev && it.pool_max != null && prev.pool_max != null)
        ? it.pool_max - prev.pool_max : null;
      const deltaAvg = (prev && it.pool_avg != null && prev.pool_avg != null)
        ? it.pool_avg - prev.pool_avg : null;

      // De-cumulate for per-iteration display (uses mol_scored when available)
      const molPerIter = isCumulativeMol && prev
        ? (it[molField] || 0) - (prev[molField] || 0)
        : (it[molField] || 0);

      return {
        ...it,
        ...(fpExtra && typeof fpExtra === 'object' ? fpExtra : {}),
        ...(extra && typeof extra === 'object' ? extra : {}),
        _deltaMax: deltaMax,
        _deltaAvg: deltaAvg,
        _molPerIter: molPerIter,
      };
    });
  }, [iterations]);

  // Compute row metadata (highlights)
  const rowMeta = useMemo(() => {
    if (!flatIters.length) return [];
    return flatIters.map((it, i) => {
      const prev = flatIters[i - 1];
      const modeChanged = hasMode && prev && it.mode && prev.mode && it.mode !== prev.mode;
      const isJump = it._deltaMax != null && it._deltaMax > 0.1;

      return { modeChanged, isJump };
    });
  }, [flatIters, hasMode]);

  const totalHeight = flatIters.length * ROW_HEIGHT;
  const startIdx = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - BUFFER);
  const endIdx = Math.min(
    flatIters.length,
    Math.ceil((scrollTop + VISIBLE_ROWS * ROW_HEIGHT) / ROW_HEIGHT) + BUFFER
  );

  const onScroll = useCallback((e) => setScrollTop(e.target.scrollTop), []);

  if (!flatIters.length) return null;

  const visibleIters = flatIters.slice(startIdx, endIdx);

  return (
    <div className="iterations-table-enhanced">
      {/* Header */}
      <table className="iter-table">
        <ColGroup hasMode={hasMode} />
        <thead>
          <tr>
            <th>#</th>
            {hasMode && <th>Mode</th>}
            <th>Pool Max</th>
            <th>Pool Avg</th>
            <th>{'\u0394'} Max</th>
            <th>{'\u0394'} Avg</th>
            <th>NI</th>
            <th>Dup</th>
            <th>Mol</th>
            <th>Mol/s</th>
            <th>Time</th>
            <th>Ent</th>
          </tr>
        </thead>
      </table>

      {/* Virtualized body */}
      <div
        ref={scrollRef}
        onScroll={onScroll}
        style={{ height: VISIBLE_ROWS * ROW_HEIGHT, overflowY: 'auto' }}
      >
        <div style={{ height: totalHeight, position: 'relative' }}>
          <table className="iter-table" style={{ position: 'absolute', top: startIdx * ROW_HEIGHT, width: '100%' }}>
            <ColGroup hasMode={hasMode} />
            <tbody>
              {visibleIters.map((it, vi) => {
                const idx = startIdx + vi;
                const meta = rowMeta[idx];
                const isExpanded = expandedRow === it.iteration;
                const isEven = idx % 2 === 0;

                // Row background — subtle alternation only, no red backgrounds
                let bg = isEven ? 'rgba(255,255,255,0.02)' : 'transparent';
                if (meta.modeChanged) bg = 'rgba(56, 189, 248, 0.06)';

                const molDisplay = it._molPerIter;
                // Use dup_ratio directly when available (reliable for both cumulative and per-iter miners)
                const dupPct = it.dup_ratio != null ? it.dup_ratio * 100 : (molDisplay ? (it._seenPerIter / molDisplay * 100) : 0);
                const dupStr = molDisplay || it.dup_ratio != null ? dupPct.toFixed(0) + '%' : '\u2014';
                const molPerSec = it.duration_s > 0 ? (molDisplay / it.duration_s).toFixed(0) : '\u2014';

                return (
                  <Fragment key={it.iteration}>
                    <tr
                      className={[
                        'iter-row',
                        meta.modeChanged ? 'iter-row-mode-change' : '',
                        isExpanded ? 'iter-row-expanded' : '',
                      ].filter(Boolean).join(' ')}
                      style={{ height: ROW_HEIGHT, background: bg, cursor: 'pointer' }}
                      onClick={() => setExpandedRow(isExpanded ? null : it.iteration)}
                      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setExpandedRow(isExpanded ? null : it.iteration); } }}
                      tabIndex={0}
                      role="button"
                    >
                      <td className="mono iter-cell-num">{it.iteration}</td>

                      {hasMode && (
                        <td><ModeBadge mode={it.mode} changed={meta.modeChanged} /></td>
                      )}

                      <td className="mono">{it.pool_max?.toFixed(4) || '\u2014'}</td>
                      <td className="mono" style={{ color: 'rgba(255,255,255,0.5)' }}>{it.pool_avg?.toFixed(4) || '\u2014'}</td>
                      <td className="mono"><DeltaCell value={it._deltaMax} isJump={meta.isJump} /></td>
                      <td className="mono"><DeltaCell value={it._deltaAvg} /></td>
                      <td className="mono"><NICell value={it.no_improvement_counter} isCseries={isCseries} /></td>
                      <td className="mono"><DupCell value={dupPct} display={dupStr} /></td>
                      <td className="mono">{molDisplay || '\u2014'}</td>
                      <td className="mono">{molPerSec}</td>
                      <td className="mono" style={{ color: 'rgba(255,255,255,0.5)' }}>{it.duration_s > 0 ? it.duration_s.toFixed(0) + 's' : '\u2014'}</td>
                      <td className="mono"><EntropyCell value={it.pool_entropy} /></td>
                    </tr>
                    {isExpanded && (
                      <tr className="iter-row-detail">
                        <td colSpan={hasMode ? 12 : 11}>
                          <ExpandedRow iteration={it} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

/* --- Shared colgroup for header + body alignment --- */
function ColGroup({ hasMode }) {
  // Percentages ensure header and virtualized body stay perfectly aligned
  // with table-layout: fixed
  if (hasMode) {
    return (
      <colgroup>
        <col style={{ width: '4%' }} />   {/* # */}
        <col style={{ width: '11%' }} />  {/* Mode */}
        <col style={{ width: '9%' }} />   {/* Pool Max */}
        <col style={{ width: '9%' }} />   {/* Pool Avg */}
        <col style={{ width: '9%' }} />   {/* Δ Max */}
        <col style={{ width: '9%' }} />   {/* Δ Avg */}
        <col style={{ width: '5%' }} />   {/* NI */}
        <col style={{ width: '6%' }} />   {/* Dup */}
        <col style={{ width: '7%' }} />   {/* Mol */}
        <col style={{ width: '7%' }} />   {/* Mol/s */}
        <col style={{ width: '7%' }} />   {/* Time */}
        <col style={{ width: '17%' }} />  {/* Ent */}
      </colgroup>
    );
  }
  return (
    <colgroup>
      <col style={{ width: '5%' }} />   {/* # */}
      <col style={{ width: '10%' }} />  {/* Pool Max */}
      <col style={{ width: '10%' }} />  {/* Pool Avg */}
      <col style={{ width: '10%' }} />  {/* Δ Max */}
      <col style={{ width: '10%' }} />  {/* Δ Avg */}
      <col style={{ width: '6%' }} />   {/* NI */}
      <col style={{ width: '7%' }} />   {/* Dup */}
      <col style={{ width: '7%' }} />   {/* Mol */}
      <col style={{ width: '7%' }} />   {/* Mol/s */}
      <col style={{ width: '7%' }} />   {/* Time */}
      <col style={{ width: '21%' }} />  {/* Ent */}
    </colgroup>
  );
}

/* --- Mode badge with color --- */
function ModeBadge({ mode, changed }) {
  if (!mode) return <span className="iter-dash">{'\u2014'}</span>;
  const color = MODE_COLORS[mode] || '#888';
  return (
    <span
      className="iter-mode-badge"
      style={{
        background: color + '1a',
        color: color,
        borderColor: changed ? color : 'transparent',
      }}
    >
      {changed && <span className="iter-star">{'\u2605'}</span>}
      {mode}
    </span>
  );
}

/* --- Delta with color bar --- */
function DeltaCell({ value, isJump }) {
  if (value == null || value === 0) return <span className="iter-dash">{'\u2014'}</span>;
  const color = isJump ? CHART_COLORS.green : value > 0 ? '#4ade80' : CHART_COLORS.red;
  return (
    <span className="iter-delta" style={{ color, fontWeight: isJump ? 700 : 400 }}>
      {value > 0 ? '+' : ''}{value.toFixed(4)}
      {isJump && <span className="iter-delta-bar" style={{ background: CHART_COLORS.green }} />}
    </span>
  );
}

/* --- NI with severity color (thresholds adapt to C-series large NI) --- */
function NICell({ value, isCseries }) {
  if (value == null) return <span className="iter-dash">{'\u2014'}</span>;
  let color = 'rgba(255,255,255,0.6)';
  if (isCseries) {
    // C-series NI is sub-iteration count (100s-1000s), not loop-level
    color = 'rgba(255,255,255,0.5)';
  } else {
    if (value > 8) color = CHART_COLORS.red;
    else if (value > 5) color = CHART_COLORS.amber;
    else if (value > 2) color = 'rgba(255,255,255,0.7)';
  }
  return <span style={{ color }}>{value}</span>;
}

/* --- Entropy with gate threshold color --- */
function EntropyCell({ value }) {
  if (value == null) return <span className="iter-dash">{'\u2014'}</span>;
  const GATE = 0.25;
  let color = 'rgba(255,255,255,0.6)';
  if (value < GATE) color = CHART_COLORS.red;
  else if (value < GATE + 0.05) color = CHART_COLORS.amber;
  return <span style={{ color }}>{value.toFixed(4)}</span>;
}

/* --- Dup with severity color --- */
function DupCell({ value, display }) {
  let color = 'rgba(255,255,255,0.5)';
  if (value > 30) color = CHART_COLORS.red;
  else if (value > 15) color = CHART_COLORS.amber;
  else if (value > 5) color = 'rgba(255,255,255,0.6)';
  return <span style={{ color }}>{display}</span>;
}

/* --- Param pills instead of raw text --- */
function ParamPills({ iteration, paramKeys }) {
  // Show params that are present; hide zero values for yield-type fields (not informative)
  const HIDE_WHEN_ZERO = new Set(['exploit_yield', 'exploitability', 'surrogate_r2', 'mutation_prob', 'elite_frac']);
  const pills = paramKeys
    .filter(k => iteration[k] != null && !(HIDE_WHEN_ZERO.has(k) && iteration[k] === 0))
    .map(k => {
      const reg = PARAM_REGISTRY[k];
      const label = reg?.label || k.replace(/.*_/, '');
      const color = reg?.color || '#888';
      const v = iteration[k];
      const fmt = typeof v === 'number' ? (Math.abs(v) < 1 ? v.toFixed(2) : v.toFixed(0)) : v;
      return { key: k, label, color, value: fmt };
    });

  if (!pills.length) return <span className="iter-dash">{'\u2014'}</span>;

  return (
    <div className="iter-param-pills">
      {pills.map(p => (
        <span key={p.key} className="iter-param-pill" style={{ borderColor: p.color + '55', color: p.color }}>
          <span className="iter-param-label">{p.label}</span>
          <span className="iter-param-value">{p.value}</span>
        </span>
      ))}
    </div>
  );
}

/* --- Expanded row with grouped params --- */

// Internal/computed fields to hide from detail view
const SKIP_KEYS = new Set([
  'iteration', 'id', 'benchmark_run_id', 'created_at',
  '_deltaMax', '_deltaAvg', '_molPerIter', '_seenPerIter',
  'fp_extra', 'extra_metrics',  // parsed inline, not shown raw
]);

// Human-readable labels for common keys
const KEY_LABELS = {
  pool_max: 'Pool Max', pool_avg: 'Pool Avg', pool_entropy: 'Entropy',
  pool_max_delta: 'Max Delta', pool_max_flat: 'Flat Count', pool_max_ni: 'NI Counter',
  target_avg: 'Target Avg', antitarget_avg: 'Antitarget Avg',
  duration_s: 'Duration', total_time_s: 'Total Time', gen_time_s: 'Gen Time', score_time_s: 'Score Time',
  mol_generated: 'Mol Generated', mol_scored: 'Mol Scored', mol_seen_before: 'Mol Seen Before',
  dup_percent: 'Dup %', dup_ratio: 'Dup Ratio', mode: 'Mode',
  no_improvement_counter: 'NI Counter', ts_coverage: 'TS Coverage',
  surrogate_tau: 'Surrogate Tau', blocks_explored_A: 'Blocks A', blocks_explored_B: 'Blocks B',
  mutation_prob: 'Mutation Prob', elite_frac: 'Elite Frac', exploit_yield: 'Exploit Yield',
  synthon_frac: 'Synthon Frac', surrogate_filter_ratio: 'Surrogate Filter', entropy_injections: 'Entropy Inj.',
};

function prettyKey(k) {
  if (KEY_LABELS[k]) return KEY_LABELS[k];
  // Convert snake_case to Title Case
  return k.replace(/^_+/, '').replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

function fmtValue(k, v) {
  if (v == null || v === '') return '\u2014';
  if (typeof v === 'object') return JSON.stringify(v);
  if (typeof v === 'number') {
    // Timing fields: add "s" suffix
    if (k.endsWith('_s') || k === 'duration_s') return `${v.toFixed(1)}s`;
    // Ratio/percentage fields
    if (k.includes('ratio') || k.includes('frac') || k === 'ts_coverage') return v.toFixed(4);
    // Score fields
    if (k.startsWith('pool_') || k.includes('_avg') || k === 'exploit_yield' || k === 'surrogate_tau') return v.toFixed(4);
    // Integer-ish
    if (Number.isInteger(v) || Math.abs(v) >= 10) return v.toLocaleString();
    return v.toFixed(2);
  }
  return String(v);
}

function ExpandedRow({ iteration }) {
  // Group entries by category
  const score = [], timing = [], params = [], molecules = [], other = [];
  const scoreKeys = new Set(['pool_max', 'pool_avg', 'pool_entropy', 'pool_max_delta', 'pool_max_flat', 'pool_max_ni', 'target_avg', 'antitarget_avg']);
  const timingKeys = new Set(['duration_s', 'gen_time_s', 'score_time_s', 'total_time_s']);
  const molKeys = new Set(['mol_generated', 'mol_scored', 'mol_seen_before', 'dup_percent', 'dup_ratio']);

  for (const [k, v] of Object.entries(iteration)) {
    if (SKIP_KEYS.has(k) || v == null || v === '') continue;
    if (scoreKeys.has(k)) score.push([k, v]);
    else if (timingKeys.has(k)) timing.push([k, v]);
    else if (molKeys.has(k)) molecules.push([k, v]);
    else if (PARAM_REGISTRY[k]) params.push([k, v]);
    else other.push([k, v]);
  }

  return (
    <div className="iter-expanded">
      {score.length > 0 && <ExpandedGroup title="Score" entries={score} color={CHART_COLORS.sky} />}
      {params.length > 0 && <ExpandedGroup title="Params" entries={params} color={CHART_COLORS.purple} />}
      {timing.length > 0 && <ExpandedGroup title="Timing" entries={timing} color={CHART_COLORS.amber} />}
      {molecules.length > 0 && <ExpandedGroup title="Molecules" entries={molecules} color={CHART_COLORS.green} />}
      {other.length > 0 && <ExpandedGroup title="Other" entries={other} color="rgba(255,255,255,0.4)" />}
    </div>
  );
}

function ExpandedGroup({ title, entries, color }) {
  return (
    <div className="iter-expanded-group">
      <span className="iter-expanded-title" style={{ color }}>{title}</span>
      <div className="iter-expanded-entries">
        {entries.map(([k, v]) => (
          <div key={k} className="iter-expanded-entry">
            <span className="iter-expanded-key">{prettyKey(k)}</span>
            <span className="iter-expanded-val">{fmtValue(k, v)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
