import { useState, useEffect, useMemo, memo, Fragment } from 'react';
import { LoadingBar, EmptyState } from '../Shared';
import { api } from '../../api/client';
import { ClipboardList, Wrench, CheckCircle, XCircle, Trash2, Minus } from 'lucide-react';

const STATUS_CONFIG = {
    PROPOSED: { icon: <ClipboardList size={14} />, color: '#60a5fa', bg: 'rgba(96,165,250,0.12)' },
    IMPLEMENTED: { icon: <Wrench size={14} />, color: '#f59e0b', bg: 'rgba(245,158,11,0.12)' },
    SUCCESS: { icon: <CheckCircle size={14} />, color: 'var(--emerald)', bg: 'rgba(16,185,129,0.12)' },
    FAILURE: { icon: <XCircle size={14} />, color: 'var(--error)', bg: 'rgba(239,68,68,0.10)' },
    NEUTRAL: { icon: <Minus size={14} />, color: 'var(--text-muted)', bg: 'rgba(255,255,255,0.06)' },
    ABANDONED: { icon: <Trash2 size={14} />, color: '#6b7280', bg: 'rgba(107,114,128,0.12)' },
};

const PRIORITY_COLOR = { P0: '#ef4444', P1: '#f59e0b', P2: '#6b7280' };
const PRIORITY_ORDER = { P0: 0, P1: 1, P2: 2 };

const FILTER_OPTIONS = ['ALL', 'PROPOSED', 'IMPLEMENTED', 'SUCCESS', 'FAILURE', 'NEUTRAL', 'ABANDONED'];
const SORT_OPTIONS = [
    { value: 'newest', label: 'Newest' },
    { value: 'confidence', label: 'Confidence' },
    { value: 'priority', label: 'Priority' },
    { value: 'type', label: 'Type' },
];

/** Render expected_metrics regardless of format (list or dict from backfill) */
function formatMetrics(metrics) {
    if (!metrics) return null;
    if (Array.isArray(metrics)) {
        return metrics.map(m => `${m.metric} ${m.op} ${m.value}`).join(', ');
    }
    // dict format from backfill: {"pool_avg": ">=1.35"}
    return Object.entries(metrics).map(([k, v]) => `${k} ${v}`).join(', ');
}

function formatActualMetrics(metrics) {
    if (!metrics) return null;
    if (Array.isArray(metrics)) {
        return metrics.map(m => `${m.metric} = ${m.value}`).join(', ');
    }
    return Object.entries(metrics).map(([k, v]) => `${k} = ${v}`).join(', ');
}

function rateColor(rate) {
    if (rate == null) return '#6b7280';
    if (rate > 0.3) return 'var(--emerald)';
    if (rate > 0) return '#f59e0b';
    return 'var(--error)';
}

function formatRate(rate) {
    if (rate == null) return '—';
    return `${Math.round(rate * 100)}%`;
}

const StatsCard = memo(function StatsCard({ stats }) {
    if (!stats) return null;
    const byType = stats.by_type || {};
    const typeEntries = Object.entries(byType);
    return (
        <div style={{
            marginBottom: 20, padding: 16,
            background: 'rgba(255,255,255,0.03)', borderRadius: 12,
            border: '1px solid rgba(255,255,255,0.08)',
        }}>
            <div style={{
                display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
                gap: 12,
            }}>
                <div>
                    <div style={{ fontSize: 11, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1 }}>Total</div>
                    <div style={{ fontSize: 24, fontWeight: 700 }}>{stats.total}</div>
                </div>
                {Object.entries(stats.by_status || {}).map(([status, count]) => {
                    const cfg = STATUS_CONFIG[status] || {};
                    return (
                        <div key={status}>
                            <div style={{ fontSize: 11, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1 }}>
                                {cfg.icon} {status}
                            </div>
                            <div style={{ fontSize: 24, fontWeight: 700, color: cfg.color }}>{count}</div>
                        </div>
                    );
                })}
                {stats.confidence_calibration && (
                    <div>
                        <div style={{ fontSize: 11, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1 }}>
                            High Conf Rate
                        </div>
                        <div style={{ fontSize: 24, fontWeight: 700 }}>
                            {stats.confidence_calibration.high_conf_success_rate != null
                                ? `${Math.round(stats.confidence_calibration.high_conf_success_rate * 100)}%`
                                : '—'}
                        </div>
                    </div>
                )}
            </div>
            {typeEntries.length > 0 && (
                <div style={{ marginTop: 14, paddingTop: 14, borderTop: '1px solid rgba(255,255,255,0.08)' }}>
                    <div style={{ fontSize: 11, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
                        Success Rate by Type
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 60px 60px', gap: '4px 12px', fontSize: 12 }}>
                        <div style={{ fontWeight: 700, color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Type</div>
                        <div style={{ fontWeight: 700, color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase', textAlign: 'right' }}>Total</div>
                        <div style={{ fontWeight: 700, color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase', textAlign: 'right' }}>Rate</div>
                        {typeEntries.map(([type, data]) => (
                            <Fragment key={type}>
                                <div style={{ color: 'var(--text-secondary)' }}>{type}</div>
                                <div style={{ textAlign: 'right' }}>{data.total}</div>
                                <div style={{ textAlign: 'right', fontWeight: 600, color: rateColor(data.rate) }}>
                                    {formatRate(data.rate)}
                                </div>
                            </Fragment>
                        ))}
                    </div>
                </div>
            )}
        </div>
    );
});

const ExperimentCard = memo(function ExperimentCard({ exp }) {
    const [expanded, setExpanded] = useState(false);
    const cfg = STATUS_CONFIG[exp.status] || {};
    const pColor = PRIORITY_COLOR[exp.priority] || '#6b7280';

    return (
        <div
            onClick={() => setExpanded(!expanded)}
            style={{
                padding: '14px 16px', marginBottom: 8, borderRadius: 10,
                background: cfg.bg || 'rgba(255,255,255,0.03)',
                border: `1px solid rgba(255,255,255,0.08)`,
                cursor: 'pointer', transition: 'background 0.15s',
            }}
        >
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <span style={{ fontSize: 14, fontWeight: 700, flex: 1 }}>
                    {cfg.icon} {exp.name}
                </span>
                <span style={{
                    fontSize: 11, fontWeight: 700, color: pColor,
                    padding: '2px 8px', borderRadius: 4,
                    background: `${pColor}22`,
                }}>{exp.priority}</span>
                <span style={{
                    fontSize: 11, padding: '2px 8px', borderRadius: 4,
                    background: 'rgba(255,255,255,0.06)', color: 'var(--text-muted)',
                }}>{exp.mutation_type}</span>
                <span style={{ fontSize: 12, color: cfg.color, fontWeight: 600 }}>
                    {exp.confidence_pct}%
                </span>
            </div>
            <div style={{ display: 'flex', gap: 12, marginTop: 6, fontSize: 11, color: 'var(--text-muted)', flexWrap: 'wrap' }}>
                <span>from: {exp.origin_miner}</span>
                {exp.impl_miner && <span>→ {exp.impl_miner}</span>}
                {exp.effort_min && <span>{exp.effort_min}min</span>}
                {exp.is_contrarian && <span style={{ color: '#f59e0b' }}>contrarian</span>}
                {exp.origin_run_id && (
                    <span style={{ color: '#60a5fa' }}>Run #{exp.origin_run_id}</span>
                )}
                {exp.impl_run_id && (
                    <span style={{ color: '#60a5fa' }}>&rarr; Run #{exp.impl_run_id}</span>
                )}
                {exp.epoch_tested && (
                    <span>Epoch {exp.epoch_tested}</span>
                )}
            </div>
            {expanded && (
                <div style={{ marginTop: 12, paddingTop: 12, borderTop: '1px solid rgba(255,255,255,0.08)' }}>
                    <p style={{ fontSize: 13, lineHeight: 1.5, margin: '0 0 8px' }}>{exp.description}</p>
                    {(exp.status === 'SUCCESS' || exp.status === 'FAILURE') && (
                        <div style={{
                            padding: '10px 12px', borderRadius: 8, marginBottom: 10,
                            background: cfg.bg, border: `1px solid ${cfg.color}33`,
                        }}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, fontWeight: 600, color: cfg.color, marginBottom: exp.lesson ? 6 : 0 }}>
                                <span>{cfg.icon}</span>
                                <span>{exp.status}</span>
                                {exp.lesson && (
                                    <span style={{ fontWeight: 400, fontStyle: 'italic', fontSize: 12, color: 'var(--text-secondary)', marginLeft: 4 }}>
                                        — {exp.lesson}
                                    </span>
                                )}
                            </div>
                            {(exp.expected_metrics || exp.actual_metrics) && (
                                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginTop: 8, fontSize: 12 }}>
                                    {exp.expected_metrics && (
                                        <div>
                                            <div style={{ color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase', marginBottom: 2 }}>Expected</div>
                                            <div style={{ color: 'var(--text-secondary)' }}>{formatMetrics(exp.expected_metrics)}</div>
                                        </div>
                                    )}
                                    {exp.actual_metrics && (
                                        <div>
                                            <div style={{ color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase', marginBottom: 2 }}>Actual</div>
                                            <div style={{ color: cfg.color }}>{formatActualMetrics(exp.actual_metrics)}</div>
                                        </div>
                                    )}
                                </div>
                            )}
                        </div>
                    )}
                    {exp.status !== 'SUCCESS' && exp.status !== 'FAILURE' && exp.expected_metrics && (
                        <div style={{ fontSize: 12, color: 'var(--text-muted)', marginBottom: 4 }}>
                            <strong>Expected:</strong> {formatMetrics(exp.expected_metrics)}
                        </div>
                    )}
                    {exp.status !== 'SUCCESS' && exp.status !== 'FAILURE' && exp.actual_metrics && (
                        <div style={{ fontSize: 12, color: cfg.color, marginBottom: 4 }}>
                            <strong>Actual:</strong> {formatActualMetrics(exp.actual_metrics)}
                        </div>
                    )}
                    {exp.status !== 'SUCCESS' && exp.status !== 'FAILURE' && exp.lesson && (
                        <div style={{ fontSize: 12, fontStyle: 'italic', color: 'var(--text-secondary)', marginBottom: 4 }}>
                            Lesson: {exp.lesson}
                        </div>
                    )}
                    {exp.failure_reason && (
                        <div style={{ fontSize: 12, color: 'var(--error)' }}>
                            Reason: {exp.failure_reason}
                        </div>
                    )}
                </div>
            )}
        </div>
    );
});

function ExperimentTab() {
    const [experiments, setExperiments] = useState([]);
    const [stats, setStats] = useState(null);
    const [filter, setFilter] = useState('ALL');
    const [sortBy, setSortBy] = useState('newest');
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        let cancelled = false;
        async function load() {
            setLoading(true);
            try {
                const [expData, statsData] = await Promise.all([
                    api.experiments.list(),
                    api.experiments.stats(),
                ]);
                if (!cancelled) {
                    setExperiments(expData);
                    setStats(statsData);
                }
            } catch (err) {
                console.error('Failed to load experiments', err);
            } finally {
                if (!cancelled) setLoading(false);
            }
        }
        load();
        return () => { cancelled = true; };
    }, []);

    const sorted = useMemo(() => {
        const filtered = filter === 'ALL' ? [...experiments] : experiments.filter(e => e.status === filter);
        switch (sortBy) {
            case 'confidence':
                return filtered.sort((a, b) => (b.confidence_pct ?? 0) - (a.confidence_pct ?? 0));
            case 'priority':
                return filtered.sort((a, b) => (PRIORITY_ORDER[a.priority] ?? 9) - (PRIORITY_ORDER[b.priority] ?? 9));
            case 'type':
                return filtered.sort((a, b) => (a.mutation_type || '').localeCompare(b.mutation_type || ''));
            case 'newest':
            default:
                return filtered.sort((a, b) => b.id - a.id);
        }
    }, [experiments, filter, sortBy]);

    if (loading) return <LoadingBar />;
    if (!experiments.length) return <EmptyState message="No experiments yet" />;

    const btnStyle = (active) => ({
        padding: '4px 12px', borderRadius: 6, fontSize: 12, fontWeight: 600,
        border: 'none', cursor: 'pointer',
        background: active ? 'var(--accent)' : 'rgba(255,255,255,0.06)',
        color: active ? '#fff' : 'var(--text-muted)',
    });

    return (
        <div>
            <StatsCard stats={stats} />
            <div style={{ display: 'flex', gap: 16, marginBottom: 16, flexWrap: 'wrap', alignItems: 'center' }}>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    {FILTER_OPTIONS.map(opt => (
                        <button key={opt} onClick={() => setFilter(opt)} style={btnStyle(filter === opt)}>
                            {opt}
                        </button>
                    ))}
                </div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center', marginLeft: 'auto' }}>
                    <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>Sort:</span>
                    {SORT_OPTIONS.map(opt => (
                        <button key={opt.value} onClick={() => setSortBy(opt.value)} style={btnStyle(sortBy === opt.value)}>
                            {opt.label}
                        </button>
                    ))}
                </div>
            </div>
            <div style={{ fontSize: 11, color: 'var(--text-muted)', marginBottom: 8 }}>
                {sorted.length} experiment{sorted.length !== 1 ? 's' : ''}
            </div>
            {sorted.map(exp => <ExperimentCard key={exp.id} exp={exp} />)}
        </div>
    );
}

export default ExperimentTab;
