// frontend/src/components/benchmark/DecompositionChart.jsx
import { useMemo } from 'react';
import {
  ResponsiveContainer, ComposedChart, Line, XAxis, YAxis,
  CartesianGrid, Tooltip,
} from 'recharts';
import { analyticsPanelStyle, analyticsTitleStyle } from './analyticsStyles';
import { CHART_COLORS } from '../../constants/chartColors';
import { SplitSquareHorizontal } from 'lucide-react';

export default function DecompositionChart({ iterations }) {
  const chartData = useMemo(() => {
    if (!iterations) return [];
    return iterations
      .filter(it => it.target_avg != null && it.antitarget_avg != null)
      .map(it => ({
        iteration: it.iteration,
        target_avg: it.target_avg,
        antitarget_avg: it.antitarget_avg,
        pool_max: it.pool_max,
      }));
  }, [iterations]);

  const diagnosis = useMemo(() => {
    if (chartData.length < 5) return null;
    const last5 = chartData.slice(-5);
    const first5 = chartData.slice(0, 5);

    const targetDelta = last5[last5.length - 1].target_avg - first5[0].target_avg;
    const antiDelta = last5[last5.length - 1].antitarget_avg - first5[0].antitarget_avg;
    const targetRecent = last5[last5.length - 1].target_avg - last5[0].target_avg;
    const antiRecent = last5[last5.length - 1].antitarget_avg - last5[0].antitarget_avg;
    const ratio = last5[last5.length - 1].target_avg / (last5[last5.length - 1].antitarget_avg || 1);

    if (ratio > 4) return { text: 'Target-dominant — boa separacao entre target e antitarget', color: CHART_COLORS.green };
    if (Math.abs(targetRecent) < 0.01 && antiRecent > 0.01) return { text: 'Ceiling por arrasto de antitarget — target parou mas antitarget subindo', color: CHART_COLORS.red };
    if (Math.abs(targetRecent) < 0.01 && Math.abs(antiRecent) < 0.01) return { text: 'Ceiling por saturacao de target — ambos estagnados', color: CHART_COLORS.amber };
    if (targetRecent > 0.01 && antiRecent > 0.01) return { text: 'Target e antitarget subindo juntos — diversidade insuficiente', color: CHART_COLORS.orange };
    return null;
  }, [chartData]);

  // Visibility: need at least 3 points with target_avg
  if (chartData.length === 0) return null;
  if (chartData.length < 3) return <div className="decomposition-chart" style={{ display: 'none' }} />;

  const count = chartData.length;
  const tickInterval = count <= 30 ? 0 : Math.round(count / 15);

  return (
    <div style={analyticsPanelStyle} className="decomposition-chart">
      <div style={analyticsTitleStyle}>
        <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <SplitSquareHorizontal size={14} style={{ opacity: 0.6 }} />
          Score Decomposition
        </span>
        <div style={{ display: 'flex', gap: 12, fontSize: 9, fontWeight: 400 }}>
          <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
            <span style={{ width: 10, height: 2, background: CHART_COLORS.green, display: 'inline-block', borderRadius: 1 }} />
            Target
          </span>
          <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
            <span style={{ width: 10, height: 2, background: CHART_COLORS.red, display: 'inline-block', borderRadius: 1 }} />
            Antitarget
          </span>
          <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
            <span style={{ width: 10, height: 2, background: CHART_COLORS.sky, display: 'inline-block', borderRadius: 1, borderTop: '1px dashed ' + CHART_COLORS.sky }} />
            Pool Max
          </span>
        </div>
      </div>

      <ResponsiveContainer width="100%" height={180}>
        <ComposedChart data={chartData} margin={{ top: 5, right: 10, bottom: 5, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
          <XAxis dataKey="iteration" tick={{ fill: 'rgba(255,255,255,0.4)', fontSize: 10 }} interval={tickInterval} />
          <YAxis tick={{ fill: 'rgba(255,255,255,0.4)', fontSize: 10 }} domain={['auto', 'auto']} />
          <Tooltip content={<DecompTooltip />} />
          <Line type="monotone" dataKey="target_avg" stroke={CHART_COLORS.green} strokeWidth={2} dot={false} name="Target Avg" />
          <Line type="monotone" dataKey="antitarget_avg" stroke={CHART_COLORS.red} strokeWidth={2} dot={false} name="Antitarget Avg" />
          <Line type="monotone" dataKey="pool_max" stroke={CHART_COLORS.sky} strokeWidth={1.5} strokeDasharray="4 2" dot={false} name="Pool Max" />
        </ComposedChart>
      </ResponsiveContainer>

      {diagnosis && (
        <div data-testid="decomposition-diagnosis" style={{
          marginTop: 8, padding: '6px 10px', borderRadius: 6,
          background: diagnosis.color + '15', border: `1px solid ${diagnosis.color}33`,
          fontSize: 11, color: diagnosis.color,
        }}>
          {diagnosis.text}
        </div>
      )}
    </div>
  );
}

function DecompTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const d = payload[0]?.payload;
  if (!d) return null;
  const ratio = d.antitarget_avg ? (d.target_avg / d.antitarget_avg).toFixed(1) : '—';

  return (
    <div style={{
      background: 'rgba(0,0,0,0.9)', border: '1px solid rgba(255,255,255,0.15)',
      borderRadius: 8, padding: '8px 12px', fontSize: 11, lineHeight: 1.6,
    }}>
      <div style={{ fontWeight: 700, marginBottom: 4 }}>Iter {d.iteration}</div>
      <div>Target: <span style={{ color: CHART_COLORS.green }}>{d.target_avg?.toFixed(4)}</span></div>
      <div>Antitarget: <span style={{ color: CHART_COLORS.red }}>{d.antitarget_avg?.toFixed(4)}</span></div>
      <div>Pool Max: <span style={{ color: CHART_COLORS.sky }}>{d.pool_max?.toFixed(4)}</span></div>
      <div>Ratio: <span style={{ color: ratio > 4 ? CHART_COLORS.green : ratio > 2 ? CHART_COLORS.yellow : CHART_COLORS.red }}>{ratio}x</span></div>
    </div>
  );
}
