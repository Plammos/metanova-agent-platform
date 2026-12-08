// frontend/src/components/benchmark/NarrativeChart.jsx
import { useMemo, useState } from 'react';
import {
  ResponsiveContainer, ComposedChart, AreaChart, Line, Area, XAxis, YAxis,
  CartesianGrid, Tooltip, ReferenceArea, ReferenceLine, Brush,
} from 'recharts';
import { analyticsPanelStyle, analyticsTitleStyle } from './analyticsStyles';
import { MODE_COLORS, CHART_COLORS } from './AnalyticsCharts';
import { PARAM_REGISTRY, getAvailableParams, detectEvents } from '../../utils/narrativeParams';
import { LineChart as LineChartIcon } from 'lucide-react';

export default function NarrativeChart({ iterations }) {
  const [tier2Enabled, setTier2Enabled] = useState({});

  // --- Data prep ---
  const chartData = useMemo(() => {
    if (!iterations || iterations.length < 2) return [];
    return iterations
      .filter(it => it.pool_avg != null || it.pool_max != null)
      .map(it => {
        // Flatten fp_extra and extra_metrics for param access
        let fpExtra = it.fp_extra;
        if (typeof fpExtra === 'string') {
          try { fpExtra = JSON.parse(fpExtra); } catch { fpExtra = null; }
        }
        let extra = it.extra_metrics;
        if (typeof extra === 'string') {
          try { extra = JSON.parse(extra); } catch { extra = null; }
        }
        return {
          iteration: it.iteration,
          pool_avg: it.pool_avg,
          pool_max: it.pool_max,
          mode: it.mode || null,
          ...Object.fromEntries(
            Object.keys(PARAM_REGISTRY).map(k => [k, it[k] ?? null])
          ),
          ...(fpExtra && typeof fpExtra === 'object' ? fpExtra : {}),
          ...(extra && typeof extra === 'object' ? extra : {}),
        };
      });
  }, [iterations]);

  // --- Mode bands: group consecutive same-mode iters ---
  const modeBands = useMemo(() => {
    if (!chartData.length || !chartData[0].mode) return [];
    const bands = [];
    let current = { mode: chartData[0].mode, start: chartData[0].iteration };
    for (let i = 1; i < chartData.length; i++) {
      if (chartData[i].mode !== current.mode) {
        bands.push({ ...current, end: chartData[i - 1].iteration });
        current = { mode: chartData[i].mode, start: chartData[i].iteration };
      }
    }
    bands.push({ ...current, end: chartData[chartData.length - 1].iteration });
    return bands;
  }, [chartData]);

  // --- Available params by tier ---
  const params = useMemo(() => getAvailableParams(iterations || []), [iterations]);

  // --- Events ---
  const events = useMemo(() => detectEvents(iterations || []), [iterations]);

  // --- Smart tick interval ---
  const count = chartData.length;
  const tickInterval = count <= 30 ? 0 : count <= 80 ? Math.round(count / 20) : count <= 200 ? Math.round(count / 15) : Math.round(count / 12);

  if (chartData.length < 2) {
    return (
      <div style={analyticsPanelStyle} className="narrative-chart">
        <p style={{ color: 'rgba(255,255,255,0.4)', textAlign: 'center', padding: 20 }}>
          Not enough data for narrative chart
        </p>
      </div>
    );
  }

  const toggleTier2 = (key) => {
    setTier2Enabled(prev => ({ ...prev, [key]: !prev[key] }));
  };

  const hasTier2Active = Object.values(tier2Enabled).some(Boolean);

  return (
    <div style={analyticsPanelStyle} className="narrative-chart">
      {/* Title + Tier 2 toggles */}
      <div style={analyticsTitleStyle}>
        <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <LineChartIcon size={14} style={{ opacity: 0.6 }} />
          Run Narrative
        </span>
        <div style={{ display: 'flex', gap: 6 }}>
          {params.tier2.map(p => (
            <button
              key={p.key}
              onClick={() => toggleTier2(p.key)}
              className={`narrative-toggle ${tier2Enabled[p.key] ? 'active' : ''}`}
              style={{
                background: tier2Enabled[p.key] ? p.color + '33' : 'rgba(255,255,255,0.05)',
                border: `1px solid ${tier2Enabled[p.key] ? p.color : 'rgba(255,255,255,0.1)'}`,
                borderRadius: 4, padding: '2px 8px', cursor: 'pointer',
                fontSize: 10, color: tier2Enabled[p.key] ? p.color : 'rgba(255,255,255,0.5)',
              }}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {/* Main chart: score lines + mode bands + events */}
      <ResponsiveContainer width="100%" height={260}>
        <ComposedChart data={chartData} margin={{ top: 5, right: 20, bottom: 5, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />

          {/* Mode bands as background */}
          {modeBands.map((band, i) => (
            <ReferenceArea
              key={i}
              yAxisId="left"
              x1={band.start}
              x2={band.end}
              fill={MODE_COLORS[band.mode] || '#666'}
              fillOpacity={0.05}
              strokeOpacity={0}
            />
          ))}

          {/* Event markers */}
          {events.filter(e => e.type === 'mode_change').map((e, i) => (
            <ReferenceLine
              key={`evt-${i}`}
              yAxisId="left"
              x={e.iteration}
              stroke={MODE_COLORS[e.label] || '#fff'}
              strokeDasharray="4 2"
              strokeOpacity={0.6}
              label={{ value: e.label, position: 'top', fontSize: 9, fill: 'rgba(255,255,255,0.6)' }}
              className="narrative-event-marker"
            />
          ))}

          <XAxis dataKey="iteration" tick={{ fill: 'rgba(255,255,255,0.4)', fontSize: 10 }} interval={tickInterval} />
          <YAxis yAxisId="left" tick={{ fill: 'rgba(255,255,255,0.4)', fontSize: 10 }} domain={['auto', 'auto']} />
          {hasTier2Active && (
            <YAxis yAxisId="right" orientation="right" tick={{ fill: 'rgba(255,255,255,0.3)', fontSize: 9 }} domain={['auto', 'auto']} />
          )}

          <Tooltip content={<NarrativeTooltip />} />

          {/* Pool lines — thicker for visibility over mode bands */}
          <Line yAxisId="left" type="monotone" dataKey="pool_max" stroke={CHART_COLORS.sky} strokeWidth={2.5} dot={count <= 60} name="Pool Max" />
          <Line yAxisId="left" type="monotone" dataKey="pool_avg" stroke="#00ffaa" strokeWidth={2} strokeDasharray="5 3" dot={false} name="Pool Avg" />

          {/* Tier 2 overlays */}
          {params.tier2.filter(p => tier2Enabled[p.key]).map(p => (
            <Line key={p.key} yAxisId="right" type="monotone" dataKey={p.key} stroke={p.color} strokeWidth={1.5} strokeDasharray="6 3" dot={false} name={p.label} />
          ))}

          {count > 30 && <Brush dataKey="iteration" height={20} stroke="rgba(255,255,255,0.2)" fill="rgba(0,0,0,0.3)" />}
        </ComposedChart>
      </ResponsiveContainer>

      {/* Sparklines for Tier 1 params */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 2, marginTop: 8 }}>
        {params.tier1.map(p => (
          <Sparkline key={p.key} data={chartData} dataKey={p.key} label={p.label} color={p.color} />
        ))}
      </div>
    </div>
  );
}

/* --- Sparkline sub-component --- */
function Sparkline({ data, dataKey, label, color }) {
  const values = data.map(d => d[dataKey]).filter(v => v != null);
  if (values.length < 2) return null;

  return (
    <div className="narrative-sparkline" style={{ display: 'flex', alignItems: 'center', gap: 8, height: 28 }}>
      <span style={{ width: 32, fontSize: 10, color: color, fontWeight: 600, textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
        {label}
      </span>
      <ResponsiveContainer width="100%" height={24}>
        <AreaChart data={data}>
          <Area type="monotone" dataKey={dataKey} fill={color} fillOpacity={0.15} stroke={color} strokeWidth={1} />
        </AreaChart>
      </ResponsiveContainer>
      <span style={{ width: 48, fontSize: 9, color: 'rgba(255,255,255,0.5)', fontFamily: 'var(--font-mono)', textAlign: 'right' }}>
        {values[values.length - 1]?.toFixed(values[values.length - 1] < 1 ? 2 : 0)}
      </span>
    </div>
  );
}

/* --- Custom tooltip --- */
function NarrativeTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const d = payload[0]?.payload;
  if (!d) return null;

  return (
    <div style={{
      background: 'rgba(0,0,0,0.9)', border: '1px solid rgba(255,255,255,0.15)',
      borderRadius: 8, padding: '8px 12px', fontSize: 11, lineHeight: 1.6,
    }}>
      <div style={{ fontWeight: 700, marginBottom: 4 }}>
        Iter {d.iteration} {d.mode && <span style={{ color: MODE_COLORS[d.mode] || '#888', marginLeft: 6 }}>{d.mode}</span>}
      </div>
      <div>Pool Max: <span style={{ color: CHART_COLORS.sky }}>{d.pool_max?.toFixed(4)}</span></div>
      <div>Pool Avg: <span style={{ color: '#00ffaa' }}>{d.pool_avg?.toFixed(4)}</span></div>
      {d.pool_max_delta != null && d.pool_max_delta !== 0 && <div>{'\u0394'}: <span style={{ color: CHART_COLORS.green }}>+{d.pool_max_delta.toFixed(4)}</span></div>}
      {d.no_improvement_counter != null && d.no_improvement_counter > 0 && <div style={{ color: CHART_COLORS.amber }}>NI: {d.no_improvement_counter}</div>}
      {d.dup_ratio != null && d.dup_ratio > 0 && <div style={{ color: CHART_COLORS.red }}>Dup: {(d.dup_ratio * 100).toFixed(1)}%</div>}
      {d.exploit_yield != null && d.exploit_yield > 0 && <div style={{ color: CHART_COLORS.blue }}>Yield: {d.exploit_yield.toFixed(3)}</div>}
    </div>
  );
}
