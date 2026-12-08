// frontend/src/components/benchmark/EfficiencyPanel.jsx
import { useMemo } from 'react';
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip,
} from 'recharts';
import { analyticsPanelStyle, analyticsTitleStyle, analyticsStatStyle } from './analyticsStyles';
import { CHART_COLORS } from '../../constants/chartColors';
import { Gauge } from 'lucide-react';

function colorForRange(val, thresholds) {
  // thresholds = { redAbove, redBelow, yellowAbove, yellowBelow } — anything else is green
  if (thresholds.redAbove != null && val > thresholds.redAbove) return CHART_COLORS.red;
  if (thresholds.redBelow != null && val < thresholds.redBelow) return CHART_COLORS.red;
  if (thresholds.yellowAbove != null && val > thresholds.yellowAbove) return CHART_COLORS.yellow;
  if (thresholds.yellowBelow != null && val < thresholds.yellowBelow) return CHART_COLORS.yellow;
  return CHART_COLORS.green;
}

function trend(values) {
  if (values.length < 4) return { icon: '➡', color: 'rgba(255,255,255,0.4)' };
  const recent = values.slice(-3);
  const earlier = values.slice(-6, -3);
  if (!earlier.length) return { icon: '➡', color: 'rgba(255,255,255,0.4)' };
  const avgRecent = recent.reduce((a, b) => a + b, 0) / recent.length;
  const avgEarlier = earlier.reduce((a, b) => a + b, 0) / earlier.length;
  const delta = avgRecent - avgEarlier;
  if (delta > avgEarlier * 0.05) return { icon: '↗', color: CHART_COLORS.red };
  if (delta < -avgEarlier * 0.05) return { icon: '↘', color: CHART_COLORS.green };
  return { icon: '➡', color: 'rgba(255,255,255,0.4)' };
}

export default function EfficiencyPanel({ iterations }) {
  const stats = useMemo(() => {
    if (!iterations?.length) return null;

    const withTiming = iterations.filter(it => it.gen_time_s != null && it.score_time_s != null && it.duration_s > 0);
    const scorePcts = withTiming.map(it => (it.score_time_s / (it.gen_time_s + it.score_time_s)) * 100);
    const dupPcts = iterations
      .filter(it => it.mol_generated > 0)
      .map(it => ((it.mol_seen_before || 0) / it.mol_generated) * 100);
    const throughputs = iterations
      .filter(it => it.duration_s > 0)
      .map(it => it.mol_generated / it.duration_s);

    const avgScoreDom = scorePcts.length ? scorePcts.reduce((a, b) => a + b, 0) / scorePcts.length : null;
    const avgDup = dupPcts.length ? dupPcts.reduce((a, b) => a + b, 0) / dupPcts.length : null;
    const avgThroughput = throughputs.length ? throughputs.reduce((a, b) => a + b, 0) / throughputs.length : null;

    return {
      scoreDom: avgScoreDom, scoreDomTrend: trend(scorePcts),
      scoreDomColor: avgScoreDom != null ? colorForRange(avgScoreDom, { redAbove: 75, yellowAbove: 60 }) : '#888',
      dup: avgDup, dupTrend: trend(dupPcts),
      dupColor: avgDup != null ? colorForRange(avgDup, { redAbove: 30, yellowAbove: 15 }) : '#888',
      throughput: avgThroughput, throughputTrend: trend(throughputs),
      throughputColor: avgThroughput != null ? colorForRange(avgThroughput, { redBelow: 15, yellowBelow: 30 }) : '#888',
      hasTimingChart: withTiming.length >= 3,
    };
  }, [iterations]);

  const barData = useMemo(() => {
    if (!iterations) return [];
    return iterations
      .filter(it => it.gen_time_s != null && it.score_time_s != null && it.duration_s > 0)
      .map(it => {
        const total = it.duration_s || 1;
        return {
          iteration: it.iteration,
          gen: +((it.gen_time_s / total) * 100).toFixed(1),
          score: +((it.score_time_s / total) * 100).toFixed(1),
          overhead: +(Math.max(0, 100 - (it.gen_time_s / total) * 100 - (it.score_time_s / total) * 100)).toFixed(1),
        };
      });
  }, [iterations]);

  if (!stats) return null;

  return (
    <div style={analyticsPanelStyle} className="efficiency-panel">
      <div style={analyticsTitleStyle}>
        <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <Gauge size={14} style={{ opacity: 0.6 }} />
          Efficiency
        </span>
      </div>

      {/* Stats row */}
      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 10 }}>
        {stats.scoreDom != null && (
          <Stat label="Score Dominance" value={`${stats.scoreDom.toFixed(0)}%`} color={stats.scoreDomColor} trend={stats.scoreDomTrend} />
        )}
        {stats.dup != null && (
          <Stat label="Dup Rate" value={`${stats.dup.toFixed(0)}%`} color={stats.dupColor} trend={stats.dupTrend} />
        )}
        {stats.throughput != null && (
          <Stat label="Throughput" value={`${stats.throughput.toFixed(0)}/s`} color={stats.throughputColor} trend={stats.throughputTrend} />
        )}
      </div>

      {/* Stacked bar */}
      {stats.hasTimingChart && (
        <ResponsiveContainer width="100%" height={140}>
          <BarChart data={barData} margin={{ top: 0, right: 0, bottom: 0, left: 0 }}>
            <XAxis dataKey="iteration" hide />
            <YAxis hide domain={[0, 100]} />
            <Tooltip content={<EffTooltip />} />
            <Bar dataKey="gen" stackId="a" fill="#4a90d9" />
            <Bar dataKey="score" stackId="a" fill="#d94a4a" />
            <Bar dataKey="overhead" stackId="a" fill="#666" />
          </BarChart>
        </ResponsiveContainer>
      )}

      {/* Legend */}
      {stats.hasTimingChart && (
        <div style={{ display: 'flex', gap: 12, justifyContent: 'center', marginTop: 6 }}>
          <LegendItem color="#4a90d9" label="Gen" />
          <LegendItem color="#d94a4a" label="Score" />
          <LegendItem color="#666" label="Overhead" />
        </div>
      )}
    </div>
  );
}

function Stat({ label, value, color, trend: t }) {
  return (
    <div style={{ textAlign: 'center' }}>
      <div style={{ fontSize: 10, color: 'rgba(255,255,255,0.5)', marginBottom: 2 }}>{label}</div>
      <div style={{ ...analyticsStatStyle, color, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 4 }}>
        {value}
        {t && <span style={{ color: t.color, fontSize: 12 }}>{t.icon}</span>}
      </div>
    </div>
  );
}

function LegendItem({ color, label }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 9, color: 'rgba(255,255,255,0.5)' }}>
      <div style={{ width: 10, height: 10, borderRadius: 2, background: color }} />
      {label}
    </div>
  );
}

function EffTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const d = payload[0]?.payload;
  return (
    <div style={{
      background: 'rgba(0,0,0,0.9)', border: '1px solid rgba(255,255,255,0.15)',
      borderRadius: 8, padding: '6px 10px', fontSize: 11,
    }}>
      <div style={{ fontWeight: 700 }}>Iter {d?.iteration}</div>
      <div><span style={{ color: '#4a90d9' }}>Gen: {d?.gen}%</span></div>
      <div><span style={{ color: '#d94a4a' }}>Score: {d?.score}%</span></div>
      <div><span style={{ color: '#888' }}>Overhead: {d?.overhead}%</span></div>
    </div>
  );
}
