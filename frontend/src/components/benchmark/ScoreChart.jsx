import { useMemo } from 'react';
import { TrendingUp } from 'lucide-react';
import {
    ResponsiveContainer,
    AreaChart,
    Area,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    Line,
    Bar,
    ComposedChart,
    ReferenceArea,
    ReferenceLine,
} from 'recharts';
import { CHART_COLORS } from '../../constants/chartColors';

const statStyle = {
    fontFamily: 'var(--font-mono)', fontSize: '11px', fontWeight: 600,
};

function ScoreChartTooltip({ active, payload }) {
    if (!active || !payload?.length) return null;
    const d = payload[0]?.payload;
    if (!d) return null;
    return (
        <div style={{
            background: 'rgba(10,15,28,0.95)',
            border: '1px solid rgba(0,255,170,0.2)',
            borderRadius: '8px',
            padding: '10px 14px',
            minWidth: '180px',
            backdropFilter: 'blur(8px)',
        }}>
            <div style={{ fontWeight: 600, marginBottom: 6, fontSize: 12, color: '#fff' }}>Iteration {d.iteration}</div>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3, fontSize: 12 }}>
                <span style={{ color: 'rgba(255,255,255,0.7)' }}>Pool Avg</span>
                <span style={{ color: '#00ffaa', fontWeight: 600, fontFamily: 'var(--font-mono)' }}>{d.pool_avg?.toFixed(4)}</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3, fontSize: 12 }}>
                <span style={{ color: 'rgba(255,255,255,0.7)' }}>Pool Max</span>
                <span style={{ color: CHART_COLORS.sky, fontFamily: 'var(--font-mono)' }}>{d.pool_max?.toFixed(4)}</span>
            </div>
            {d.pool_entropy != null && (
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3, fontSize: 12 }}>
                    <span style={{ color: 'rgba(255,255,255,0.7)' }}>Entropy</span>
                    <span style={{ color: d.pool_entropy < 0.25 ? CHART_COLORS.red : CHART_COLORS.orange, fontWeight: 600, fontFamily: 'var(--font-mono)' }}>{d.pool_entropy.toFixed(4)}</span>
                </div>
            )}
            {d.delta != null && (
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, borderTop: '1px solid rgba(255,255,255,0.1)', paddingTop: 4, marginTop: 4 }}>
                    <span style={{ color: 'rgba(255,255,255,0.7)' }}>Δ Increment</span>
                    <span style={{ color: d.delta >= 0 ? '#00ffaa' : CHART_COLORS.red, fontWeight: 600, fontFamily: 'var(--font-mono)' }}>
                        {d.delta >= 0 ? '+' : ''}{d.delta.toFixed(4)}
                    </span>
                </div>
            )}
            {d.pool_max_flat != null && d.pool_max_flat > 0 && (
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, borderTop: '1px solid rgba(255,255,255,0.1)', paddingTop: 4, marginTop: 4 }}>
                    <span style={{ color: 'rgba(255,255,255,0.7)' }}>Stagnation</span>
                    <span style={{ color: d.pool_max_flat >= 10 ? CHART_COLORS.red : d.pool_max_flat >= 5 ? CHART_COLORS.amber : 'rgba(255,255,255,0.85)', fontWeight: 600, fontFamily: 'var(--font-mono)' }}>{d.pool_max_flat} iters flat</span>
                </div>
            )}
            {d.duration > 0 && (
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, borderTop: '1px solid rgba(255,255,255,0.1)', paddingTop: 4, marginTop: 4 }}>
                    <span style={{ color: 'rgba(255,255,255,0.7)' }}>Duration</span>
                    <span style={{ color: 'rgba(255,255,255,0.85)', fontFamily: 'var(--font-mono)' }}>{d.duration}s</span>
                </div>
            )}
        </div>
    );
}

export default function ScoreChart({ iterations, run }) {
    const chartState = useMemo(() => {
        if (!iterations || iterations.length < 2) return null;
        const hasPoolData = iterations.some(it => it.pool_avg > 0 || it.pool_max > 0);
        if (!hasPoolData) return null;
        // Filter trailing zero-score iterations
        let scored = iterations;
        while (scored.length > 1 && scored[scored.length - 1].pool_avg === 0 && scored[scored.length - 1].pool_max === 0) {
            scored = scored.slice(0, -1);
        }

        const chartData = scored.map((it, i) => {
            const prev = i > 0 ? scored[i - 1] : null;
            return {
                iteration: it.iteration,
                pool_avg: it.pool_avg,
                pool_max: it.pool_max,
                pool_entropy: it.pool_entropy ?? null,
                delta: prev ? it.pool_avg - prev.pool_avg : null,
                duration: parseFloat((it.duration_s || 0).toFixed(1)),
                pool_max_flat: it.pool_max_flat ?? null,
            };
        });
        const hasEntropy = chartData.some(d => d.pool_entropy != null && d.pool_entropy > 0);

        // Detect stagnation zones (pool_max_flat >= 5)
        const stagnationZones = [];
        let stagnStart = null;
        let prevIter = null;
        for (const d of chartData) {
            if (d.pool_max_flat != null && d.pool_max_flat >= 5) {
                if (!stagnStart) stagnStart = d.iteration;
            } else if (stagnStart) {
                stagnationZones.push({ x1: stagnStart, x2: prevIter ?? stagnStart });
                stagnStart = null;
            }
            prevIter = d.iteration;
        }
        if (stagnStart) {
            stagnationZones.push({ x1: stagnStart, x2: chartData[chartData.length - 1].iteration });
        }

        // Score domain
        const allAvg = chartData.map(d => d.pool_avg);
        const allMax = chartData.map(d => d.pool_max);
        const minVal = Math.min(...allAvg, ...allMax);
        const maxVal = Math.max(...allAvg, ...allMax);
        const range = maxVal - minVal || 0.01;
        const yDomainMin = Math.floor((minVal - range * 0.15) * 10000) / 10000;
        const yDomainMax = Math.ceil((maxVal + range * 0.15) * 10000) / 10000;

        const lastIter = chartData[chartData.length - 1];
        const firstIter = chartData[0];
        const netDelta = lastIter.pool_avg - firstIter.pool_avg;

        // Time breakdown stats (migrated from TimeBreakdownChart)
        const totalGen = iterations.reduce((s, it) => s + (it.gen_time_s || 0), 0);
        const totalScore = iterations.reduce((s, it) => s + (it.score_time_s || 0), 0);
        const totalDur = iterations.reduce((s, it) => s + (it.duration_s || 0), 0);
        const totalOverhead = Math.max(0, totalDur - totalGen - totalScore);
        const genPct = totalDur > 0 ? ((totalGen / totalDur) * 100).toFixed(0) : 0;
        const scorePct = totalDur > 0 ? ((totalScore / totalDur) * 100).toFixed(0) : 0;
        const overheadPct = totalDur > 0 ? ((totalOverhead / totalDur) * 100).toFixed(0) : 0;

        // Plateau detection (migrated from ConvergenceChart)
        const deltas = scored.slice(1).map((it, i) => it.pool_avg - scored[i].pool_avg);
        let plateauIter = null;
        for (let i = 0; i < deltas.length - 2; i++) {
            if (Math.abs(deltas[i]) < 0.005 && Math.abs(deltas[i + 1]) < 0.005 && Math.abs(deltas[i + 2]) < 0.005) {
                plateauIter = scored[i + 1].iteration;
                break;
            }
        }
        const wastedIters = plateauIter ? scored.filter(it => it.iteration >= plateauIter).length : 0;
        const lastIteration = chartData[chartData.length - 1]?.iteration;

        // Smart tick interval for large datasets
        const count = chartData.length;
        const tickInterval = count <= 30 ? 0 : count <= 80 ? Math.round(count / 20) : count <= 200 ? Math.round(count / 15) : Math.round(count / 12);
        const hideDots = count > 80;

        // Duration domain
        const maxDuration = Math.max(...chartData.map(d => d.duration), 1);

        return { chartData, stagnationZones, yDomainMin, yDomainMax, lastIter, netDelta, genPct, scorePct, overheadPct, plateauIter, wastedIters, lastIteration, tickInterval, hideDots, maxDuration, hasEntropy };
    }, [iterations]);

    if (!chartState) {
        // No data or no pool data — show fallback or nothing
        if (!iterations || iterations.length < 2) return null;
        return (
            <div style={{
                background: 'rgba(10,15,28,0.5)',
                border: '1px solid rgba(0,255,170,0.08)',
                borderRadius: '12px',
                padding: '24px 16px',
                marginBottom: 'var(--space-4)',
                textAlign: 'center',
            }}>
                <div style={{ fontSize: 12, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'rgba(255,255,255,0.6)', marginBottom: 12 }}>
                    Performance Timeline
                </div>
                <div style={{ color: 'rgba(255,255,255,0.6)', fontSize: 12, fontStyle: 'italic' }}>
                    Per-iteration pool scores not available — bittensor suppresses INFO-level logs in Docker.
                    {run?.pool_avg > 0 && (
                        <span style={{ display: 'block', marginTop: 8, color: 'var(--accent)', fontStyle: 'normal' }}>
                            Final Pool Avg: {run.pool_avg.toFixed(4)} · Pool Max: {(run.pool_max || 0).toFixed(4)}
                        </span>
                    )}
                </div>
            </div>
        );
    }

    const { chartData, stagnationZones, yDomainMin, yDomainMax, lastIter, netDelta, genPct, scorePct, overheadPct, plateauIter, wastedIters, lastIteration, tickInterval, hideDots, maxDuration, hasEntropy } = chartState;

    return (
        <div style={{
            background: 'rgba(10,15,28,0.5)',
            border: '1px solid rgba(0,255,170,0.08)',
            borderRadius: '12px',
            padding: '16px 16px 10px 8px',
            marginBottom: 'var(--space-4)',
        }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, padding: '0 8px', flexWrap: 'wrap', gap: 8 }}>
                <span style={{ fontSize: 12, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'rgba(255,255,255,0.75)' }}>
                    <TrendingUp size={14} style={{ marginRight: 6, verticalAlign: 'middle' }} /> Performance Timeline
                </span>
                <div style={{ display: 'flex', gap: 12, fontSize: 11, color: 'rgba(255,255,255,0.7)', alignItems: 'center', flexWrap: 'wrap' }}>
                    <span>Final: <span style={{ color: '#00ffaa', fontWeight: 700, fontFamily: 'var(--font-mono)' }}>{lastIter.pool_avg.toFixed(4)}</span></span>
                    <span>Net Δ: <span style={{ color: netDelta >= 0 ? '#00ffaa' : CHART_COLORS.red, fontWeight: 700, fontFamily: 'var(--font-mono)' }}>{netDelta >= 0 ? '+' : ''}{netDelta.toFixed(4)}</span></span>
                    <span style={{ color: 'rgba(255,255,255,0.35)' }}>|</span>
                    <span style={{ ...statStyle, color: '#34d399' }}>Gen: {genPct}%</span>
                    <span style={{ ...statStyle, color: '#60a5fa' }}>Score: {scorePct}%</span>
                    <span style={{ ...statStyle, color: '#F59E0B' }}>OH: {overheadPct}%</span>
                    {plateauIter && (
                        <>
                            <span style={{ color: 'rgba(255,255,255,0.35)' }}>|</span>
                            <span style={{ ...statStyle, color: 'var(--warning)' }}>Plateau: iter {plateauIter}</span>
                            <span style={{ ...statStyle, color: 'var(--error)' }}>Wasted: {wastedIters}</span>
                        </>
                    )}
                </div>
            </div>
            <ResponsiveContainer width="100%" height={220}>
                <ComposedChart data={chartData} margin={{ top: 10, right: 20, left: 10, bottom: 5 }}>
                    <defs>
                        <linearGradient id="iterAvgGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#00ffaa" stopOpacity={0.35} />
                            <stop offset="95%" stopColor="#00ffaa" stopOpacity={0.02} />
                        </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
                    <XAxis
                        dataKey="iteration"
                        tick={{ fill: 'rgba(255,255,255,0.6)', fontSize: 10 }}
                        axisLine={{ stroke: 'rgba(255,255,255,0.08)' }}
                        tickLine={false}
                        interval={tickInterval}
                    />
                    <YAxis
                        yAxisId="left"
                        domain={[yDomainMin, yDomainMax]}
                        tick={{ fill: 'rgba(255,255,255,0.6)', fontSize: 10, fontFamily: 'var(--font-mono)' }}
                        axisLine={false}
                        tickLine={false}
                        width={50}
                        tickFormatter={(v) => v.toFixed(2)}
                    />
                    <YAxis
                        yAxisId="right"
                        orientation="right"
                        domain={[0, maxDuration * 1.2]}
                        tick={{ fill: 'rgba(255,255,255,0.35)', fontSize: 9, fontFamily: 'var(--font-mono)' }}
                        axisLine={false}
                        tickLine={false}
                        width={35}
                        tickFormatter={v => `${Math.round(v)}s`}
                    />
                    {hasEntropy && (
                        <YAxis
                            yAxisId="entropy"
                            orientation="right"
                            domain={[0, 1]}
                            tick={{ fill: CHART_COLORS.orange + '99', fontSize: 9, fontFamily: 'var(--font-mono)' }}
                            axisLine={false}
                            tickLine={false}
                            width={30}
                            tickFormatter={v => v.toFixed(1)}
                        />
                    )}
                    <Tooltip content={<ScoreChartTooltip />} cursor={{ stroke: 'rgba(255,255,255,0.1)' }} />
                    {/* Stagnation zones (pool_max_flat >= 5) */}
                    {stagnationZones.map((z, i) => (
                        <ReferenceArea
                            key={`stag-${i}`}
                            yAxisId="left"
                            x1={z.x1}
                            x2={z.x2}
                            fill="rgba(239,68,68,0.06)"
                            stroke="rgba(239,68,68,0.15)"
                            strokeDasharray="3 2"
                        />
                    ))}
                    {/* Plateau shading */}
                    {plateauIter && (
                        <ReferenceArea
                            yAxisId="left"
                            x1={plateauIter}
                            x2={lastIteration}
                            fill="rgba(255,255,255,0.04)"
                            stroke="none"
                        />
                    )}
                    {plateauIter && (
                        <ReferenceLine
                            yAxisId="left"
                            x={plateauIter}
                            stroke="var(--warning)"
                            strokeDasharray="5 3"
                            strokeOpacity={0.6}
                        />
                    )}
                    {/* Duration bars (background) */}
                    <Bar
                        yAxisId="right"
                        dataKey="duration"
                        fill="rgba(255,255,255,0.06)"
                        radius={[2, 2, 0, 0]}
                        name="Duration"
                    />
                    {/* Score lines */}
                    <Area
                        yAxisId="left"
                        type="monotone"
                        dataKey="pool_avg"
                        stroke="#00ffaa"
                        strokeWidth={2.5}
                        fill="url(#iterAvgGrad)"
                        dot={hideDots ? false : { r: 3.5, fill: '#0a0f1c', stroke: '#00ffaa', strokeWidth: 2 }}
                        activeDot={{ r: 5, fill: '#00ffaa', stroke: '#0a0f1c', strokeWidth: 2 }}
                        name="Pool Avg"
                    />
                    <Line
                        yAxisId="left"
                        type="monotone"
                        dataKey="pool_max"
                        stroke={CHART_COLORS.sky}
                        strokeWidth={1.5}
                        strokeDasharray="4 3"
                        dot={hideDots ? false : { r: 2, fill: CHART_COLORS.sky }}
                        activeDot={{ r: 4, fill: CHART_COLORS.sky }}
                        name="Pool Max"
                    />
                    {hasEntropy && (
                        <Line
                            yAxisId="entropy"
                            type="monotone"
                            dataKey="pool_entropy"
                            stroke={CHART_COLORS.orange}
                            strokeWidth={1.5}
                            dot={false}
                            activeDot={{ r: 3, fill: CHART_COLORS.orange }}
                            name="Entropy"
                            connectNulls
                        />
                    )}
                    {hasEntropy && (
                        <ReferenceLine
                            yAxisId="entropy"
                            y={0.25}
                            stroke={CHART_COLORS.red}
                            strokeDasharray="6 3"
                            strokeOpacity={0.5}
                            label={{ value: 'Gate 0.25', position: 'right', fill: CHART_COLORS.red, fontSize: 9, fontFamily: 'var(--font-mono)' }}
                        />
                    )}
                </ComposedChart>
            </ResponsiveContainer>
            <div style={{ display: 'flex', gap: 20, justifyContent: 'center', marginTop: 4 }}>
                <span style={{ fontSize: 10, color: 'rgba(255,255,255,0.6)', display: 'flex', alignItems: 'center', gap: 4 }}>
                    <span style={{ display: 'inline-block', width: 10, height: 2, background: '#00ffaa', borderRadius: 2 }}></span>
                    Pool Avg
                </span>
                <span style={{ fontSize: 10, color: 'rgba(255,255,255,0.6)', display: 'flex', alignItems: 'center', gap: 4 }}>
                    <span style={{ display: 'inline-block', width: 10, height: 2, background: CHART_COLORS.sky, borderRadius: 2, borderTop: `1px dashed ${CHART_COLORS.sky}` }}></span>
                    Pool Max
                </span>
                <span style={{ fontSize: 10, color: 'rgba(255,255,255,0.4)', display: 'flex', alignItems: 'center', gap: 4 }}>
                    <span style={{ display: 'inline-block', width: 10, height: 8, background: 'rgba(255,255,255,0.1)', borderRadius: 1 }}></span>
                    Duration
                </span>
                {hasEntropy && (
                    <span style={{ fontSize: 10, color: CHART_COLORS.orange, display: 'flex', alignItems: 'center', gap: 4 }}>
                        <span style={{ display: 'inline-block', width: 10, height: 2, background: CHART_COLORS.orange, borderRadius: 2 }}></span>
                        Entropy
                    </span>
                )}
                {hasEntropy && (
                    <span style={{ fontSize: 10, color: CHART_COLORS.red + '80', display: 'flex', alignItems: 'center', gap: 4 }}>
                        <span style={{ display: 'inline-block', width: 10, height: 1, background: CHART_COLORS.red, borderRadius: 1, borderTop: `1px dashed ${CHART_COLORS.red}` }}></span>
                        Gate 0.25
                    </span>
                )}
                {plateauIter && (
                    <span style={{ fontSize: 10, color: 'var(--warning)', display: 'flex', alignItems: 'center', gap: 4 }}>
                        <span style={{ display: 'inline-block', width: 10, height: 2, background: 'var(--warning)', borderRadius: 2 }}></span>
                        Plateau
                    </span>
                )}
            </div>
        </div>
    );
}
