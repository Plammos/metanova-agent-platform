import { useState, useEffect, useMemo } from 'react';
import { useApi } from '../hooks/useApi';
import { api } from '../api/client';
import { LoadingBar, PageHeader, EmptyState, ErrorBanner, StatusBadge } from '../components/Shared';
import { AnimatedCounter, LiveIndicator, ActivityFeed } from '../components/CommandCenter';
import { useToast } from '../components/Toast';
import { ResponsiveContainer, AreaChart, Area, Tooltip, XAxis, YAxis, CartesianGrid, ReferenceLine } from 'recharts';
import {
    RefreshCw, Activity, Server, Shield, FlaskConical,
    Layers, TrendingUp, Clock,
    Cpu, ArrowUpRight, ArrowDownRight, Minus
} from 'lucide-react';

function SkeletonCard() {
    return (
        <div className="stat-card skeleton">
            <div className="skeleton-line skeleton-label" />
            <div className="skeleton-line skeleton-value" />
        </div>
    );
}

function TrendArrow({ current, previous }) {
    if (current == null || previous == null || previous === 0) return <Minus size={14} style={{ color: 'var(--text-muted)' }} />;
    if (current > previous) return <ArrowUpRight size={14} style={{ color: 'var(--success)' }} />;
    if (current < previous) return <ArrowDownRight size={14} style={{ color: 'var(--error)' }} />;
    return <Minus size={14} style={{ color: 'var(--text-muted)' }} />;
}

function buildActivityFeed(epochs, instances, scores) {
    const items = [];
    const now = new Date();

    const epochList = epochs?.epochs ?? epochs?.items ?? [];
    if (epochList.length > 0) {
        const latest = epochList[0];
        items.push({
            id: `epoch-${latest.epoch_number}`,
            text: `Epoch #${latest.epoch_number} collected — ${latest.miner_count || 0} miners`,
            time: latest.collected_at
                ? new Date(latest.collected_at).toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' })
                : 'recently',
            type: '',
        });
    }

    if (instances?.instances?.length > 0) {
        const active = instances.instances.filter(i => ['active', 'ready'].includes(i.status?.toLowerCase()));
        if (active.length > 0) {
            items.push({
                id: 'instances-active',
                text: `${active.length} instance${active.length > 1 ? 's' : ''} running (${active.map(a => a.gpu_type || 'GPU').join(', ')})`,
                time: now.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' }),
                type: '',
            });
        }
    }

    if (scores?.runs?.length > 0) {
        const latestRun = scores.runs[0];
        items.push({
            id: `run-${latestRun.id}`,
            text: `Benchmark #${latestRun.id} (${latestRun.miner_version ?? '?'}) — score ${latestRun.score?.toFixed(4) ?? 'pending'}`,
            time: latestRun.started_at
                ? new Date(latestRun.started_at).toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' })
                : 'latest',
            type: latestRun.validated ? '' : 'warning',
        });
    }

    if (items.length === 0) {
        items.push({
            id: 'idle',
            text: 'System idle — waiting for new data',
            time: now.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' }),
            type: '',
        });
    }

    return items;
}

function ScoreTrendChart({ runs }) {
    const epochs = useMemo(() => {
        if (!runs?.length) return [];
        return [...new Set(runs.map(r => r.epoch))].filter(Boolean).sort((a, b) => b - a);
    }, [runs]);

    const [selectedEpoch, setSelectedEpoch] = useState(null);

    useEffect(() => {
        if (epochs.length > 0 && selectedEpoch === null) {
            setSelectedEpoch(epochs[0]);
        }
    }, [epochs, selectedEpoch]);

    if (!runs?.length) return null;

    const filteredRuns = (selectedEpoch != null
        ? runs.filter(r => r.epoch === selectedEpoch)
        : runs
    ).filter(r => r.score != null && r.score > 0);

    const data = [...filteredRuns].reverse().map(r => ({
        name: `#${r.id}`,
        score: r.score,
        version: r.miner_version ?? '—',
    }));

    const scores = data.map(d => d.score).filter(s => s != null);
    const scoreMin = scores.length ? Math.min(...scores) : 0;
    const scoreMax = scores.length ? Math.max(...scores) : 1;
    const avgScore = scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : 0;
    const padding = scoreMin === scoreMax ? 0.001 : (scoreMax - scoreMin) * 0.15;
    const yDomain = [
        Math.max(0, +(scoreMin - padding).toFixed(5)),
        +(scoreMax + padding).toFixed(5),
    ];

    return (
        <div className="card chart-card" style={{ marginBottom: 'var(--space-4)' }}>
            <div className="card-header">
                <div className="card-title-group">
                    <TrendingUp size={16} className="card-title-icon" />
                    <span className="card-title">Score Evolution</span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                    {epochs.length > 0 && (
                        <select
                            className="epoch-select"
                            value={selectedEpoch ?? ''}
                            onChange={e => setSelectedEpoch(Number(e.target.value))}
                            aria-label="Select epoch"
                        >
                            {epochs.map(ep => (
                                <option key={ep} value={ep}>Epoch {ep}</option>
                            ))}
                        </select>
                    )}
                    <span className="badge accent">{filteredRuns.length} runs</span>
                </div>
            </div>
            <ResponsiveContainer width="100%" height={260}>
                <AreaChart data={data} margin={{ top: 8, right: 12, left: 4, bottom: 0 }}>
                    <defs>
                        <linearGradient id="scoreGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="var(--accent)" stopOpacity={0.35} />
                            <stop offset="50%" stopColor="var(--accent)" stopOpacity={0.1} />
                            <stop offset="100%" stopColor="var(--accent)" stopOpacity={0} />
                        </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgb(255 255 255 / 4%)" vertical={false} />
                    <XAxis dataKey="name" tick={{ fontSize: 10, fill: '#8b949e' }} tickLine={false} axisLine={false} />
                    <YAxis domain={yDomain} tick={{ fontSize: 9, fill: '#8b949e' }} tickFormatter={v => v.toFixed(4)} width={54} axisLine={false} tickLine={false} />
                    <Tooltip
                        contentStyle={{
                            background: 'var(--bg-elevated)',
                            border: '1px solid var(--border)',
                            borderRadius: 8,
                            fontSize: 12,
                            boxShadow: '0 8px 32px rgb(0 0 0 / 40%)',
                        }}
                        formatter={(val, name, props) => [`${val?.toFixed(4)}  (${props.payload.version})`, 'Score']}
                        labelStyle={{ color: 'var(--text-muted)', marginBottom: 4 }}
                    />
                    {avgScore > 0 && (
                        <ReferenceLine
                            y={avgScore}
                            stroke="var(--text-muted)"
                            strokeDasharray="4 4"
                            strokeOpacity={0.4}
                            label={{
                                value: `avg ${avgScore.toFixed(4)}`,
                                position: 'right',
                                fontSize: 9,
                                fill: '#7d8590',
                            }}
                        />
                    )}
                    <Area type="monotone" dataKey="score" stroke="var(--accent)" strokeWidth={2} fill="url(#scoreGrad)" dot={false} activeDot={{ r: 5, strokeWidth: 0, fill: 'var(--accent)' }} />
                </AreaChart>
            </ResponsiveContainer>
        </div>
    );
}

export default function DashboardPage() {
    const toast = useToast();
    const health = useApi(() => api.health());
    const epochs = useApi(() => api.epochs.list(0, 1));
    const instances = useApi(() => api.instances.list());
    const scores = useApi(() => api.scores.summary());
    const governance = useApi(() => api.governance.gates());

    const isLoading = health.loading || epochs.loading;

    const errors = [
        health.error && 'System Health',
        epochs.error && 'Epochs',
        instances.error && 'Instances',
        scores.error && 'Scores',
    ];

    const [actionLoading, setActionLoading] = useState(null);

    const refetchAll = () => {
        health.refetch();
        epochs.refetch();
        instances.refetch();
        scores.refetch();
        governance.refetch();
    };

    const handleSync = async () => {
        try {
            setActionLoading('sync');
            const result = await api.instances.sync();
            toast.success(`Sync complete — Updated: ${result.updated}, Deleted: ${result.deleted}, Remote: ${result.remote_count}`);
            refetchAll();
        } catch (err) {
            toast.error(`Sync failed: ${err.message}`);
        } finally {
            setActionLoading(null);
        }
    };

    const lastUpdated = !isLoading
        ? new Date().toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' })
        : null;

    const activityItems = useMemo(
        () => buildActivityFeed(epochs.data, instances.data, scores.data),
        [epochs.data, instances.data, scores.data]
    );

    // Derived metrics
    const currentEpoch = (epochs.data?.epochs?.[0] ?? epochs.data?.items?.[0])?.epoch_number;
    const currentEpochRuns = useMemo(() => {
        if (!scores.data?.runs?.length || !currentEpoch) return [];
        return scores.data.runs.filter(r => r.epoch === currentEpoch && r.score != null && r.miner_version);
    }, [scores.data, currentEpoch]);
    const bestRun = useMemo(() => {
        if (!currentEpochRuns.length) {
            return scores.data?.runs?.find(r => r.miner_version) ?? null;
        }
        return currentEpochRuns.reduce((best, r) => (r.score > (best?.score ?? 0) ? r : best), null);
    }, [currentEpochRuns, scores.data]);
    const prevBestRun = useMemo(() => {
        if (currentEpochRuns.length < 2 || !bestRun) return null;
        return currentEpochRuns
            .filter(r => r.id !== bestRun.id)
            .reduce((best, r) => (r.score > (best?.score ?? 0) ? r : best), null);
    }, [currentEpochRuns, bestRun]);
    const isOnline = health.data?.status === 'ok';
    const activeInstances = instances.data?.instances?.filter(
        i => ['active', 'ready'].includes(i.status?.toLowerCase())
    )?.length ?? 0;

    return (
        <>
            <PageHeader
                title="Dashboard"
                subtitle="Agent Platform — Subnet 68 Optimization"
            >
                <LiveIndicator />
                <button
                    className="btn btn-icon"
                    onClick={handleSync}
                    disabled={actionLoading === 'sync'}
                    title="Sync with Shadeform API"
                    aria-label="Sync instances"
                >
                    <RefreshCw size={15} className={actionLoading === 'sync' ? 'spin' : ''} />
                    <span>Sync</span>
                </button>
            </PageHeader>

            <ErrorBanner errors={errors} onRetry={refetchAll} />

            {isLoading && <LoadingBar />}

            {/* Hero Section — Best Score + Status */}
            {!isLoading && bestRun && (
                <div className="dashboard-hero" style={{ marginBottom: 'var(--space-4)' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', position: 'relative', zIndex: 1 }}>
                        <div>
                            <div className="hero-label">Best Score — Epoch {currentEpoch ?? '—'}</div>
                            <div className="hero-score">{bestRun.score?.toFixed(4) ?? '—'}</div>
                            <div className="hero-meta">
                                <div className="hero-meta-item">
                                    <FlaskConical size={14} />
                                    <span>{bestRun.miner_version ?? '—'}</span>
                                </div>
                                <div className="hero-divider" />
                                <div className="hero-meta-item">
                                    <span>Run #{bestRun.id}</span>
                                </div>
                                <div className="hero-divider" />
                                <div className="hero-meta-item">
                                    <TrendArrow current={bestRun.score} previous={prevBestRun?.score} />
                                    <span style={{ color: bestRun.score > (prevBestRun?.score ?? 0) ? 'var(--success)' : bestRun.score < (prevBestRun?.score ?? 0) ? 'var(--error)' : 'var(--text-muted)' }}>
                                        {prevBestRun?.score ? (bestRun.score - prevBestRun.score > 0 ? '+' : '') + (bestRun.score - prevBestRun.score).toFixed(4) : '—'}
                                    </span>
                                </div>
                            </div>
                        </div>
                        <div style={{ textAlign: 'right' }}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', justifyContent: 'flex-end', marginBottom: 'var(--space-2)' }}>
                                <span className={`status-dot ${isOnline ? 'online' : 'offline'}`} />
                                <span style={{ fontSize: 'var(--text-sm)', color: isOnline ? 'var(--success)' : 'var(--error)', fontWeight: 600 }}>
                                    {isOnline ? 'Online' : 'Offline'}
                                </span>
                                <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
                                    {health.data?.version ? `v${health.data.version}` : ''}
                                </span>
                            </div>
                            <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
                                {bestRun.molecules_processed != null
                                    ? `${bestRun.molecules_processed.toLocaleString()} molecules`
                                    : ''}
                            </div>
                        </div>
                    </div>
                </div>
            )}

            {/* Quick Stats — 5 columns */}
            <div className="stat-grid stat-grid-5" style={{ marginBottom: 'var(--space-4)' }}>
                {isLoading ? (
                    <>
                        <SkeletonCard /><SkeletonCard /><SkeletonCard /><SkeletonCard /><SkeletonCard />
                    </>
                ) : (
                    <>
                        <div className="stat-card">
                            <div className="stat-card-icon-row">
                                <div className="stat-icon-circle accent">
                                    <Layers size={16} />
                                </div>
                                <div className="stat-label">Epochs</div>
                            </div>
                            <AnimatedCounter value={epochs.data?.count ?? 0} className="accent" />
                        </div>

                        <div className="stat-card">
                            <div className="stat-card-icon-row">
                                <div className="stat-icon-circle info">
                                    <Cpu size={16} />
                                </div>
                                <div className="stat-label">Instances</div>
                            </div>
                            <span className="stat-value-animated info mono">
                                {activeInstances}
                            </span>
                            <div className="stat-change">
                                {instances.data?.count ?? 0} total
                            </div>
                        </div>

                        <div className="stat-card">
                            <div className="stat-card-icon-row">
                                <div className="stat-icon-circle accent">
                                    <FlaskConical size={16} />
                                </div>
                                <div className="stat-label">Runs</div>
                            </div>
                            <span className="stat-value-animated accent mono">
                                {scores.data?.runs?.length ?? 0}
                            </span>
                        </div>
                    </>
                )}
            </div>

            {/* Score Trend — taller */}
            {scores.data?.runs?.length > 1 && (
                <ScoreTrendChart runs={scores.data.runs} />
            )}

            {/* Bottom Grid — 2/3 + 1/3 asymmetric */}
            <div className="dashboard-grid-2-1">
                {/* Recent Runs — wider */}
                <div className="card">
                    <div className="card-header">
                        <div className="card-title-group">
                            <FlaskConical size={14} className="card-title-icon" />
                            <span className="card-title">Recent Runs</span>
                        </div>
                        <span className="badge accent">
                            {scores.data?.runs?.length ?? 0}
                        </span>
                    </div>
                    {scores.data?.runs?.length > 0 ? (
                        <div className="table-container">
                            <table>
                                <thead>
                                    <tr>
                                        <th>Run</th>
                                        <th>Status</th>
                                        <th>Miner</th>
                                        <th>Mols</th>
                                        <th>Score</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {scores.data.runs.slice(0, 7).map(r => (
                                        <tr key={r.id}>
                                            <td className="mono">#{r.id}</td>
                                            <td><StatusBadge status={r.status} run={r} /></td>
                                            <td className="mono">{r.miner_version ?? '—'}</td>
                                            <td className="mono">{r.molecules_processed != null ? r.molecules_processed.toLocaleString() : '—'}</td>
                                            <td>
                                                <span className="badge accent">{r.score?.toFixed(4)}</span>
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    ) : (
                        <EmptyState icon={<FlaskConical size={28} />} text="No scored runs" />
                    )}
                </div>

                {/* Right sidebar — stacked cards */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
                    {/* Activity Feed */}
                    <div className="card">
                        <div className="card-header">
                            <div className="card-title-group">
                                <Activity size={14} className="card-title-icon" />
                                <span className="card-title">Activity</span>
                            </div>
                            <LiveIndicator label="Live" />
                        </div>
                        <ActivityFeed items={activityItems} />
                    </div>

                    {/* Instances */}
                    <div className="card">
                        <div className="card-header">
                            <div className="card-title-group">
                                <Server size={14} className="card-title-icon" />
                                <span className="card-title">Instances</span>
                            </div>
                            <span className="badge info">
                                {instances.data?.count ?? 0}
                            </span>
                        </div>
                        {instances.data?.instances?.length > 0 ? (
                            <div className="table-container">
                                <table>
                                    <thead>
                                        <tr>
                                            <th>Name</th>
                                            <th>GPU</th>
                                            <th>Status</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {instances.data.instances.slice(0, 4).map((inst) => (
                                            <tr key={inst.id}>
                                                <td className="mono">{inst.name || inst.ip}</td>
                                                <td className="mono">{inst.gpu_type || '—'}</td>
                                                <td>
                                                    <span className={`badge ${inst.status === 'active' ? 'success' : 'neutral'}`}>
                                                        {inst.status}
                                                    </span>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        ) : (
                            <EmptyState icon={<Server size={28} />} text="No instances" />
                        )}
                    </div>

                    {/* Veto Gates */}
                    <div className="card">
                        <div className="card-header">
                            <div className="card-title-group">
                                <Shield size={14} className="card-title-icon" />
                                <span className="card-title">Veto Gates</span>
                            </div>
                            <span className="badge accent">
                                {governance.data ? Object.keys(governance.data).length : 0}
                            </span>
                        </div>
                        {governance.data && Object.keys(governance.data).length > 0 ? (
                            <div className="gate-list">
                                {Object.entries(governance.data).map(([name, enabled]) => (
                                    <div className="gate-item" key={name}>
                                        <span className={`status-dot ${enabled ? 'online' : 'offline'}`} />
                                        <span className="gate-name mono">
                                            {name.replace('allow_', '')}
                                        </span>
                                        <span className={`badge ${enabled ? 'success' : 'error'}`}>
                                            {enabled ? 'open' : 'blocked'}
                                        </span>
                                    </div>
                                ))}
                            </div>
                        ) : (
                            <EmptyState icon={<Shield size={28} />} text="No gates configured" />
                        )}
                    </div>
                </div>
            </div>

            {/* Footer */}
            {lastUpdated && (
                <div className="dashboard-footer">
                    <Clock size={12} />
                    <span>Last updated at {lastUpdated}</span>
                </div>
            )}
        </>
    );
}
