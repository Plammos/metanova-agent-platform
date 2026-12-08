import { useEffect, useState } from 'react';
import { api } from '../../api/client';
import { LoadingBar } from '../Shared';
import {
    ResponsiveContainer,
    LineChart,
    Line,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    BarChart,
    Bar,
    ComposedChart,
    ReferenceLine,
    Area,
    AreaChart,
} from 'recharts';

/* ── Design Tokens ─────────────────────────────────────────── */
const COLORS = ['#34d399', '#60a5fa', '#fbbf24', '#f472b6'];
const CHART_H = 240;

const card = {
    background: 'rgba(15, 23, 42, 0.6)',
    backdropFilter: 'blur(12px)',
    border: '1px solid rgba(255,255,255,0.06)',
    borderRadius: 12,
    padding: '20px 24px',
    marginBottom: 16,
};

const sectionTitle = {
    fontSize: 11,
    fontWeight: 700,
    textTransform: 'uppercase',
    letterSpacing: '0.1em',
    color: 'rgba(255,255,255,0.6)',
    marginBottom: 16,
    display: 'flex',
    alignItems: 'center',
    gap: 8,
};

const axisStyle = {
    fill: 'rgba(255,255,255,0.6)',
    fontSize: 10,
    fontFamily: 'var(--font-mono, monospace)',
};

const gridStroke = 'rgba(255,255,255,0.04)';

const tipStyle = {
    background: 'rgba(15, 23, 42, 0.95)',
    border: '1px solid rgba(255,255,255,0.1)',
    borderRadius: 8,
    fontSize: 11,
    fontFamily: 'var(--font-mono, monospace)',
    padding: '8px 12px',
    boxShadow: '0 8px 32px rgba(0,0,0,0.4)',
    color: '#e6edf3',
};

/* ── Legend row ────────────────────────────────────────────── */
function ChartLegend({ runIds, runs, symbol = '●' }) {
    return (
        <div style={{ display: 'flex', justifyContent: 'center', gap: 20, marginTop: 8, fontSize: 11 }}>
            {runIds.map((id, i) => {
                const src = runs[id]?.run?.code_source;
                return (
                    <span key={id} style={{ color: 'rgba(255,255,255,0.5)' }}>
                        <span style={{ color: COLORS[i] }}>{symbol}</span>{' '}
                        Run #{id}{src ? ` (${src})` : ''}
                    </span>
                );
            })}
        </div>
    );
}

/* ── 1. Summary Cards ──────────────────────────────────────── */
function SummaryCards({ runs, runIds }) {
    const metrics = [
        { key: 'final_pool_avg', label: 'Final Score', fmt: v => v?.toFixed(4) ?? '—', unit: '' },
        { key: 'convergence_iter', label: 'Conv. Iteration', fmt: v => v ?? '—', unit: '' },
        { key: 'avg_mol_per_sec', label: 'Throughput', fmt: v => v?.toFixed(1) ?? '—', unit: ' mol/s' },
        { key: 'final_dup_rate', label: 'Dup Rate', fmt: v => v != null ? v.toFixed(1) : '—', unit: '%' },
        { key: 'total_mols', label: 'Total Molecules', fmt: v => v?.toLocaleString() ?? '—', unit: '' },
        { key: 'total_time_s', label: 'Duration', fmt: v => v != null ? `${(v / 60).toFixed(1)}` : '—', unit: ' min' },
    ];

    const fmtDelta = (key, delta) => {
        if (delta == null) return '—';
        const sign = delta >= 0 ? '+' : '';
        if (key === 'final_pool_avg') return `${sign}${delta.toFixed(4)}`;
        if (key === 'total_time_s') return `${sign}${(delta / 60).toFixed(1)}m`;
        if (['final_dup_rate', 'avg_mol_per_sec'].includes(key)) return `${sign}${delta.toFixed(1)}`;
        return `${sign}${delta}`;
    };

    const isBetter = (key, delta) => {
        if (delta == null) return null;
        if (Math.abs(delta) < 0.0001) return null;
        return key === 'final_dup_rate' ? delta < 0 : key === 'total_time_s' ? delta < 0 : delta > 0;
    };

    return (
        <div style={card}>
            <div style={sectionTitle}>Summary Comparison</div>
            <div style={{
                display: 'grid',
                gridTemplateColumns: `140px repeat(${runIds.length}, 1fr) 100px`,
                gap: '0',
                fontSize: 12,
            }}>
                {/* Header row */}
                <div style={{ padding: '8px 0', borderBottom: '1px solid rgba(255,255,255,0.08)', color: 'rgba(255,255,255,0.6)', fontWeight: 600, fontSize: 10, textTransform: 'uppercase', letterSpacing: '0.05em' }}>Metric</div>
                {runIds.map((id, i) => (
                    <div key={id} style={{ padding: '8px 0', borderBottom: '1px solid rgba(255,255,255,0.08)', color: COLORS[i], fontWeight: 600, textAlign: 'center', fontSize: 10, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                        #{id} ({runs[id]?.run?.code_source ?? '?'})
                    </div>
                ))}
                <div style={{ padding: '8px 0', borderBottom: '1px solid rgba(255,255,255,0.08)', color: 'rgba(255,255,255,0.6)', fontWeight: 600, textAlign: 'center', fontSize: 10, textTransform: 'uppercase', letterSpacing: '0.05em' }}>Δ</div>

                {/* Data rows */}
                {metrics.map(({ key, label, fmt, unit }) => {
                    const vals = runIds.map(id => runs[id]?.summary?.[key]);
                    const delta = vals.length === 2 && vals[0] != null && vals[1] != null ? vals[1] - vals[0] : null;
                    const better = isBetter(key, delta);

                    return (
                        <div key={key} style={{ display: 'contents' }}>
                            <div style={{ padding: '10px 0', borderBottom: '1px solid rgba(255,255,255,0.04)', color: 'rgba(255,255,255,0.6)', fontWeight: 500 }}>
                                {label}
                            </div>
                            {runIds.map((id, i) => (
                                <div key={id} style={{
                                    padding: '10px 0', borderBottom: '1px solid rgba(255,255,255,0.04)',
                                    fontFamily: 'var(--font-mono, monospace)', textAlign: 'center',
                                    color: 'rgba(255,255,255,0.9)', fontWeight: 500,
                                }}>
                                    {fmt(runs[id]?.summary?.[key])}<span style={{ color: 'rgba(255,255,255,0.55)', fontSize: 10 }}>{unit}</span>
                                </div>
                            ))}
                            <div style={{
                                padding: '10px 0', borderBottom: '1px solid rgba(255,255,255,0.04)',
                                fontFamily: 'var(--font-mono, monospace)', textAlign: 'center', fontWeight: 600,
                                color: better == null ? 'rgba(255,255,255,0.55)' : better ? '#34d399' : '#ef4444',
                            }}>
                                {fmtDelta(key, delta)}
                            </div>
                        </div>
                    );
                })}
            </div>
        </div>
    );
}

/* ── 2. Convergence Chart ──────────────────────────────────── */
function ConvergenceChart({ runs, runIds }) {
    const maxLen = Math.max(...runIds.map(id => (runs[id]?.iterations ?? []).length), 0);
    if (maxLen < 3) return null;

    const data = [];
    for (let i = 0; i < maxLen; i++) {
        const point = { iteration: i + 1 };
        runIds.forEach(id => {
            const it = runs[id]?.iterations?.[i];
            point[`score_${id}`] = it?.pool_avg ?? null;
        });
        data.push(point);
    }

    return (
        <div style={card}>
            <div style={sectionTitle}>Convergence — Pool Avg per Iteration</div>
            <ResponsiveContainer width="100%" height={CHART_H}>
                <AreaChart data={data} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                    <defs>
                        {runIds.map((id, i) => (
                            <linearGradient key={id} id={`grad_conv_${id}`} x1="0" y1="0" x2="0" y2="1">
                                <stop offset="5%" stopColor={COLORS[i]} stopOpacity={0.2} />
                                <stop offset="95%" stopColor={COLORS[i]} stopOpacity={0} />
                            </linearGradient>
                        ))}
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                    <XAxis dataKey="iteration" tick={axisStyle} axisLine={{ stroke: 'rgba(255,255,255,0.06)' }} tickLine={false} />
                    <YAxis tick={axisStyle} axisLine={false} tickLine={false} width={58} tickFormatter={v => v.toFixed(3)} domain={['auto', 'auto']} />
                    <Tooltip contentStyle={tipStyle} formatter={(v, name) => [v?.toFixed(4), `Run #${name.split('_')[1]}`]} labelFormatter={l => `Iteration ${l}`} />
                    {runIds.map((id, i) => (
                        <Area key={id} type="monotone" dataKey={`score_${id}`}
                            stroke={COLORS[i]} strokeWidth={2.5}
                            fill={`url(#grad_conv_${id})`}
                            dot={{ r: 3, fill: COLORS[i], strokeWidth: 0 }}
                            activeDot={{ r: 5, strokeWidth: 2, stroke: '#0f172a' }}
                            connectNulls />
                    ))}
                </AreaChart>
            </ResponsiveContainer>
            <ChartLegend runIds={runIds} runs={runs} />
        </div>
    );
}

/* ── 3. Duplicate Rate Chart ───────────────────────────────── */
function DupRateChart({ runs, runIds }) {
    const maxLen = Math.max(...runIds.map(id => (runs[id]?.iterations ?? []).length), 0);
    if (maxLen < 2) return null;

    const data = [];
    for (let i = 0; i < maxLen; i++) {
        const point = { iteration: i + 1 };
        runIds.forEach(id => {
            const it = runs[id]?.iterations?.[i];
            if (it && it.mol_generated > 0) {
                point[`dup_${id}`] = parseFloat(Math.min((it.mol_seen_before / it.mol_generated) * 100, 100).toFixed(1));
            }
        });
        data.push(point);
    }

    return (
        <div style={card}>
            <div style={sectionTitle}>Duplicate Rate — % per Iteration</div>
            <ResponsiveContainer width="100%" height={CHART_H}>
                <ComposedChart data={data} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                    <XAxis dataKey="iteration" tick={axisStyle} axisLine={{ stroke: 'rgba(255,255,255,0.06)' }} tickLine={false} />
                    <YAxis domain={[0, 'auto']} tick={axisStyle} axisLine={false} tickLine={false} width={44} tickFormatter={v => `${v}%`} />
                    <Tooltip contentStyle={tipStyle} formatter={(v, name) => [`${v}%`, `Run #${name.split('_')[1]}`]} labelFormatter={l => `Iteration ${l}`} />
                    <ReferenceLine y={30} stroke="rgba(239,68,68,0.25)" strokeDasharray="6 4" label={{ value: '30%', fill: 'rgba(239,68,68,0.35)', fontSize: 9, position: 'right' }} />
                    {runIds.map((id, i) => (
                        <Line key={id} type="monotone" dataKey={`dup_${id}`}
                            stroke={COLORS[i]} strokeWidth={2.5}
                            dot={{ r: 3, fill: COLORS[i], strokeWidth: 0 }}
                            activeDot={{ r: 5, strokeWidth: 2, stroke: '#0f172a' }}
                            connectNulls />
                    ))}
                </ComposedChart>
            </ResponsiveContainer>
            <ChartLegend runIds={runIds} runs={runs} />
        </div>
    );
}

/* ── 4. Throughput Chart ───────────────────────────────────── */
function ThroughputChart({ runs, runIds }) {
    const maxLen = Math.max(...runIds.map(id => (runs[id]?.iterations ?? []).length), 0);
    if (maxLen < 2) return null;

    const data = [];
    for (let i = 0; i < maxLen; i++) {
        const point = { iteration: i + 1 };
        runIds.forEach(id => {
            const it = runs[id]?.iterations?.[i];
            if (it && it.duration_s > 0) {
                point[`mps_${id}`] = parseFloat((it.mol_generated / it.duration_s).toFixed(1));
            }
        });
        data.push(point);
    }

    return (
        <div style={card}>
            <div style={sectionTitle}>Throughput — Mol/s per Iteration</div>
            <ResponsiveContainer width="100%" height={CHART_H}>
                <AreaChart data={data} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                    <defs>
                        {runIds.map((id, i) => (
                            <linearGradient key={id} id={`grad_thr_${id}`} x1="0" y1="0" x2="0" y2="1">
                                <stop offset="5%" stopColor={COLORS[i]} stopOpacity={0.15} />
                                <stop offset="95%" stopColor={COLORS[i]} stopOpacity={0} />
                            </linearGradient>
                        ))}
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                    <XAxis dataKey="iteration" tick={axisStyle} axisLine={{ stroke: 'rgba(255,255,255,0.06)' }} tickLine={false} />
                    <YAxis tick={axisStyle} axisLine={false} tickLine={false} width={44} />
                    <Tooltip contentStyle={tipStyle} formatter={(v, name) => [`${v} mol/s`, `Run #${name.split('_')[1]}`]} labelFormatter={l => `Iteration ${l}`} />
                    {runIds.map((id, i) => (
                        <Area key={id} type="monotone" dataKey={`mps_${id}`}
                            stroke={COLORS[i]} strokeWidth={2.5}
                            fill={`url(#grad_thr_${id})`}
                            dot={{ r: 3, fill: COLORS[i], strokeWidth: 0 }}
                            activeDot={{ r: 5, strokeWidth: 2, stroke: '#0f172a' }}
                            connectNulls />
                    ))}
                </AreaChart>
            </ResponsiveContainer>
            <ChartLegend runIds={runIds} runs={runs} />
        </div>
    );
}

/* ── 5. Time Breakdown Chart ───────────────────────────────── */
function TimeBreakdownChart({ runs, runIds }) {
    const maxLen = Math.max(...runIds.map(id => (runs[id]?.iterations ?? []).length), 0);
    if (maxLen < 2) return null;

    const data = [];
    for (let i = 0; i < maxLen; i++) {
        const point = { iteration: i + 1 };
        runIds.forEach(id => {
            const it = runs[id]?.iterations?.[i];
            if (it) {
                point[`gen_${id}`] = parseFloat(it.gen_time_s?.toFixed(1) ?? 0);
                point[`score_${id}`] = parseFloat(it.score_time_s?.toFixed(1) ?? 0);
            }
        });
        data.push(point);
    }

    return (
        <div style={card}>
            <div style={sectionTitle}>Time Breakdown — Gen vs Score per Iteration (seconds)</div>
            <ResponsiveContainer width="100%" height={CHART_H}>
                <BarChart data={data} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                    <XAxis dataKey="iteration" tick={axisStyle} axisLine={{ stroke: 'rgba(255,255,255,0.06)' }} tickLine={false} />
                    <YAxis tick={axisStyle} axisLine={false} tickLine={false} width={44} tickFormatter={v => `${v}s`} />
                    <Tooltip contentStyle={tipStyle} labelFormatter={l => `Iteration ${l}`}
                        formatter={(v, name) => {
                            const parts = name.split('_');
                            const type = parts[0] === 'gen' ? 'Generate' : 'Score';
                            return [`${v}s`, `${type} (#${parts[1]})`];
                        }} />
                    {runIds.map((id, i) => (
                        <Bar key={`gen_${id}`} dataKey={`gen_${id}`}
                            stackId={`stack_${id}`}
                            fill={COLORS[i]} fillOpacity={0.7}
                            radius={[0, 0, 0, 0]} />
                    ))}
                    {runIds.map((id, i) => (
                        <Bar key={`score_${id}`} dataKey={`score_${id}`}
                            stackId={`stack_${id}`}
                            fill={COLORS[i]} fillOpacity={0.3}
                            radius={[3, 3, 0, 0]} />
                    ))}
                </BarChart>
            </ResponsiveContainer>
            <div style={{ display: 'flex', justifyContent: 'center', gap: 20, marginTop: 8, fontSize: 11 }}>
                {runIds.map((id, i) => (
                    <span key={id} style={{ color: 'rgba(255,255,255,0.5)' }}>
                        <span style={{ display: 'inline-block', width: 10, height: 10, borderRadius: 2, background: COLORS[i], opacity: 0.7, verticalAlign: 'middle', marginRight: 4 }} />
                        Gen #{id}
                        <span style={{ display: 'inline-block', width: 10, height: 10, borderRadius: 2, background: COLORS[i], opacity: 0.3, verticalAlign: 'middle', marginLeft: 10, marginRight: 4 }} />
                        Score #{id}
                    </span>
                ))}
            </div>
        </div>
    );
}

/* ── Main Panel ────────────────────────────────────────────── */
export default function ComparisonPanel({ runIds, onClose }) {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);

    useEffect(() => {
        setLoading(true);
        setError(null);
        api.benchmarks.compare(runIds)
            .then(res => { setData(res); setLoading(false); })
            .catch(err => { setError(err.message); setLoading(false); });
    }, [runIds]);

    if (loading) return <LoadingBar />;
    if (error) return <div className="run-error-detail">{error}</div>;
    if (!data?.runs) return null;

    const runs = data.runs;

    return (
        <div className="card" style={{ marginTop: 'var(--space-4)', overflow: 'hidden' }}>
            <div className="card-header" style={{ borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
                <span className="card-title" style={{ fontSize: 14, fontWeight: 700, letterSpacing: '-0.01em' }}>
                    Deep Run Comparison
                </span>
                <button className="btn btn-sm btn-ghost" onClick={onClose} style={{ opacity: 0.6 }}>✕ Close</button>
            </div>
            <div style={{ padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: 0 }}>
                <SummaryCards runs={runs} runIds={runIds} />
                <ConvergenceChart runs={runs} runIds={runIds} />
                <DupRateChart runs={runs} runIds={runIds} />
                <ThroughputChart runs={runs} runIds={runIds} />
                <TimeBreakdownChart runs={runs} runIds={runIds} />
            </div>
        </div>
    );
}
