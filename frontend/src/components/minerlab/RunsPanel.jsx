import { useState, useEffect, Fragment } from 'react';
import { LoadingBar, EmptyState, StatusBadge } from '../Shared';
import RunDetailPanel from '../benchmark/RunDetailPanel';
import ErrorBoundary from '../ErrorBoundary';
import { Play, Rocket, Scale } from 'lucide-react';

const formatDuration = (seconds) => {
    if (!seconds) return '—';
    const m = Math.floor(seconds / 60);
    const s = Math.round(seconds % 60);
    return m > 0 ? `${m}m ${s}s` : `${s}s`;
};

const formatNumber = (n) => {
    if (n == null) return '—';
    return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
};

const formatScore = (s) => s != null ? s.toFixed(4) : '—';

export default function RunsPanel({ runs = [], loading, onLaunchBenchmark, onCompare }) {
    const [selected, setSelected] = useState(new Set());
    const [expandedRunId, setExpandedRunId] = useState(null);
    const [liveMetrics, setLiveMetrics] = useState({});

    // Purge liveMetrics for runs no longer expanded — prevents unbounded growth
    useEffect(() => {
        setLiveMetrics((prev) => {
            if (Object.keys(prev).length === 0) return prev;
            if (expandedRunId == null) return {};
            const kept = prev[expandedRunId];
            if (Object.keys(prev).length === 1 && kept !== undefined) return prev;
            return kept !== undefined ? { [expandedRunId]: kept } : {};
        });
    }, [expandedRunId]);

    const toggle = (id) => {
        setSelected(prev => {
            const next = new Set(prev);
            next.has(id) ? next.delete(id) : next.add(id);
            return next;
        });
    };

    const handleCompare = () => {
        if (selected.size >= 2) onCompare?.([...selected]);
    };

    if (loading) return <LoadingBar />;
    if (!runs.length) return <EmptyState icon={<Play size={28} />} text="No benchmark runs yet for this version." />;

    return (
        <div>
            {/* Toolbar */}
            <div style={{
                display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                marginBottom: 'var(--space-3)',
            }}>
                <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)' }}>
                    {runs.length} run{runs.length !== 1 ? 's' : ''}
                    {selected.size > 0 && ` · ${selected.size} selected`}
                </span>
                <div style={{ display: 'flex', gap: 'var(--space-2)' }}>
                    {selected.size >= 2 && (
                        <button className="btn btn-primary" onClick={handleCompare}
                            style={{ fontSize: 'var(--text-xs)', padding: '4px 12px' }}>
                            <Scale size={14} style={{ marginRight: 4 }} /> Compare ({selected.size})
                        </button>
                    )}
                    <button className="btn btn-primary" onClick={onLaunchBenchmark}
                        style={{ fontSize: 'var(--text-xs)', padding: '4px 12px' }}>
                        <Rocket size={14} style={{ marginRight: 4 }} /> Run Benchmark
                    </button>
                </div>
            </div>

            {/* Runs table */}
            <div className="card" style={{ padding: 0, overflow: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 'var(--text-sm)' }}>
                    <thead>
                        <tr style={{ borderBottom: '1px solid var(--border)' }}>
                            <th style={thStyle}></th>
                            <th style={thStyle}>ID</th>
                            <th style={thStyle}>Epoch</th>
                            <th style={thStyle}>Status</th>
                            <th style={{ ...thStyle, textAlign: 'right' }}>Score</th>
                            <th style={{ ...thStyle, textAlign: 'right' }}>Iterations</th>
                            <th style={{ ...thStyle, textAlign: 'right' }}>Molecules</th>
                            <th style={{ ...thStyle, textAlign: 'right' }}>Duration</th>
                        </tr>
                    </thead>
                    <tbody>
                        {runs.map(run => {
                            const dur = run.started_at && run.completed_at
                                ? (new Date(run.completed_at) - new Date(run.started_at)) / 1000
                                : null;
                            const isSelected = selected.has(run.id);
                            const isExpanded = expandedRunId === run.id;
                            const live = liveMetrics[run.id];
                            const rowScore = live?.poolAvg > 0 ? live.poolAvg : (run.pool_avg || run.score);
                            const rowIters = live?.iterCount ?? run.iteration_count;
                            const rowMols = live?.molecules ?? run.molecules_processed;
                            return (
                                <Fragment key={run.id}>
                                    <tr
                                        onClick={() => setExpandedRunId(isExpanded ? null : run.id)}
                                        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setExpandedRunId(isExpanded ? null : run.id); } }}
                                        tabIndex={0}
                                        role="button"
                                        style={{
                                            borderBottom: isExpanded ? 'none' : '1px solid var(--border)',
                                            cursor: 'pointer',
                                            background: isExpanded
                                                ? 'rgba(14,165,233,0.08)'
                                                : isSelected ? 'rgba(14,165,233,0.06)' : 'transparent',
                                        }}
                                    >
                                        <td style={tdStyle} onClick={e => e.stopPropagation()}>
                                            <input type="checkbox" checked={isSelected}
                                                onChange={() => toggle(run.id)}
                                                style={{ cursor: 'pointer', accentColor: 'var(--accent)' }}
                                            />
                                        </td>
                                        <td style={tdStyle}>
                                            <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--accent)' }}>
                                                #{run.id}
                                            </span>
                                        </td>
                                        <td style={tdStyle}>{run.epoch_number ?? '—'}</td>
                                        <td style={tdStyle}><StatusBadge status={run.status} run={run} /></td>
                                        <td style={{ ...tdStyle, textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                            {formatScore(rowScore)}
                                        </td>
                                        <td style={{ ...tdStyle, textAlign: 'right' }}>
                                            {rowIters ?? '—'}
                                        </td>
                                        <td style={{ ...tdStyle, textAlign: 'right' }}>
                                            {formatNumber(rowMols)}
                                        </td>
                                        <td style={{ ...tdStyle, textAlign: 'right', color: 'var(--text-muted)' }}>
                                            {formatDuration(dur)}
                                        </td>
                                    </tr>
                                    {isExpanded && (
                                        <tr>
                                            <td colSpan={8} style={{ padding: 0, borderBottom: '1px solid var(--border)' }}>
                                                <ErrorBoundary>
                                                    <RunDetailPanel run={run} onLiveData={(data) => {
                                                        setLiveMetrics(prev => ({ ...prev, [run.id]: data }));
                                                    }} />
                                                </ErrorBoundary>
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
    );
}

const thStyle = {
    textAlign: 'left', padding: '8px 12px',
    color: 'var(--text-muted)', fontWeight: 500,
    fontSize: 'var(--text-xs)', textTransform: 'uppercase',
    letterSpacing: '0.05em',
};

const tdStyle = { padding: '10px 12px', whiteSpace: 'nowrap' };
