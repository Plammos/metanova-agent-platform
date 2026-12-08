import { useState, useEffect } from 'react';
import { api } from '../../api/client';
import { LoadingBar } from '../Shared';
import { Trophy, TrendingUp, Scale } from 'lucide-react';

const formatScore = (s) => s != null ? Number(s).toFixed(4) : '—';

export default function CompareView({ runIds = [], onClose }) {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);

    useEffect(() => {
        if (runIds.length < 2) return;
        setLoading(true);
        api.benchmarks.compare(runIds)
            .then(d => { setData(d); setError(null); })
            .catch(e => setError(e.message))
            .finally(() => setLoading(false));
    }, [runIds]);

    if (loading) return <LoadingBar />;
    if (error) return (
        <div className="card" style={{ color: 'var(--red, #ef4444)' }}>
            Compare failed: {error}
            <button className="btn" onClick={onClose} style={{ marginLeft: 'var(--space-3)' }}>Close</button>
        </div>
    );
    if (!data?.runs) return null;

    const entries = Object.entries(data.runs);
    const METRICS = [
        { key: 'final_pool_avg', label: 'Final Score', format: formatScore },
        { key: 'convergence_iter', label: 'Convergence Iter', format: v => v ?? '—' },
        { key: 'iteration_count', label: 'Iterations', format: v => v ?? '—' },
        { key: 'total_mols', label: 'Total Molecules', format: v => v?.toLocaleString() ?? '—' },
        { key: 'total_dups', label: 'Duplicates', format: v => v?.toLocaleString() ?? '—' },
        { key: 'final_dup_rate', label: 'Dup Rate %', format: v => v != null ? `${v}%` : '—' },
        { key: 'avg_mol_per_sec', label: 'Mol/s', format: v => v ?? '—' },
        {
            key: 'total_time_s', label: 'Wall Time', format: v => {
                if (!v) return '—';
                const m = Math.floor(v / 60);
                const s = Math.round(v % 60);
                return `${m}m ${s}s`;
            }
        },
    ];

    // Find best values for highlighting
    const bestValues = {};
    METRICS.forEach(m => {
        const vals = entries.map(([, e]) => e.summary?.[m.key]).filter(v => v != null);
        if (m.key === 'final_dup_rate') {
            bestValues[m.key] = Math.min(...vals);
        } else if (m.key === 'total_time_s') {
            bestValues[m.key] = Math.min(...vals);
        } else {
            bestValues[m.key] = Math.max(...vals);
        }
    });

    // Convergence chart data
    const maxIter = Math.max(...entries.map(([, e]) => e.iterations?.length || 0));
    const chartHeight = 140;

    return (
        <div className="card" style={{ position: 'relative' }}>
            <div style={{
                display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                marginBottom: 'var(--space-3)',
            }}>
                <h3 style={{ margin: 0, fontSize: 'var(--text-md)' }}>
                    <Scale size={16} style={{ marginRight: 6, verticalAlign: 'middle' }} /> Run Comparison ({entries.length} runs)
                </h3>
                <button className="btn" onClick={onClose}
                    style={{ fontSize: 'var(--text-xs)', padding: '4px 10px' }}>
                    ✕ Close
                </button>
            </div>

            {/* Summary Table */}
            <div style={{ overflow: 'auto', marginBottom: 'var(--space-4)' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 'var(--text-sm)' }}>
                    <thead>
                        <tr style={{ borderBottom: '1px solid var(--border)' }}>
                            <th style={thStyle}>Metric</th>
                            {entries.map(([id, e]) => (
                                <th key={id} style={{ ...thStyle, textAlign: 'center' }}>
                                    <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--accent)' }}>
                                        #{e.run?.id}
                                    </span>
                                    <br />
                                    <span style={{ fontSize: '10px', color: 'var(--text-muted)' }}>
                                        Epoch {e.run?.epoch_number}
                                    </span>
                                </th>
                            ))}
                        </tr>
                    </thead>
                    <tbody>
                        {METRICS.map(m => (
                            <tr key={m.key} style={{ borderBottom: '1px solid var(--border)' }}>
                                <td style={{ ...tdStyle, color: 'var(--text-muted)', fontWeight: 500 }}>
                                    {m.label}
                                </td>
                                {entries.map(([id, e]) => {
                                    const val = e.summary?.[m.key];
                                    const isBest = val != null && val === bestValues[m.key] && entries.length > 1;
                                    return (
                                        <td key={id} style={{
                                            ...tdStyle, textAlign: 'center',
                                            fontFamily: 'var(--font-mono)',
                                            color: isBest ? 'var(--emerald)' : 'var(--text-primary)',
                                            fontWeight: isBest ? 700 : 400,
                                        }}>
                                            {m.format(val)}
                                            {isBest && <Trophy size={12} style={{ marginLeft: 4, verticalAlign: 'middle', color: 'var(--emerald)' }} />}
                                        </td>
                                    );
                                })}
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>

            {/* Convergence Lines (pure CSS/SVG) */}
            {maxIter > 1 && (
                <div>
                    <h4 style={{ margin: '0 0 var(--space-2)', fontSize: 'var(--text-sm)', color: 'var(--text-muted)' }}>
                        <TrendingUp size={14} style={{ marginRight: 6, verticalAlign: 'middle' }} /> Convergence (pool_avg per iteration)
                    </h4>
                    <div style={{ position: 'relative', height: chartHeight, background: 'var(--surface-2)', borderRadius: 'var(--radius-sm)', overflow: 'hidden' }}>
                        <svg width="100%" height={chartHeight} viewBox={`0 0 ${maxIter} ${chartHeight}`} preserveAspectRatio="none">
                            {entries.map(([id, e], idx) => {
                                const iters = e.iterations || [];
                                if (iters.length < 2) return null;
                                const maxVal = Math.max(...iters.map(it => it.pool_avg || 0), 0.001);
                                const points = iters.map((it, i) => {
                                    const x = (i / (maxIter - 1)) * maxIter;
                                    const y = chartHeight - ((it.pool_avg || 0) / maxVal) * (chartHeight - 10);
                                    return `${x},${y}`;
                                }).join(' ');
                                return (
                                    <polyline key={id} points={points}
                                        fill="none"
                                        stroke={COLORS[idx % COLORS.length]}
                                        strokeWidth="2"
                                        vectorEffect="non-scaling-stroke"
                                    />
                                );
                            })}
                        </svg>
                        {/* Legend */}
                        <div style={{
                            position: 'absolute', top: '6px', right: '8px',
                            display: 'flex', gap: 'var(--space-2)', fontSize: '10px',
                        }}>
                            {entries.map(([id, e], idx) => (
                                <span key={id} style={{ color: COLORS[idx % COLORS.length], fontWeight: 600 }}>
                                    ● #{e.run?.id}
                                </span>
                            ))}
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}

const COLORS = ['#38bdf8', '#34d399', '#fbbf24', '#f87171', '#34d399', '#fb923c'];

const thStyle = {
    textAlign: 'left', padding: '8px 12px',
    color: 'var(--text-muted)', fontWeight: 500,
    fontSize: 'var(--text-xs)', textTransform: 'uppercase',
};

const tdStyle = { padding: '8px 12px', whiteSpace: 'nowrap' };
