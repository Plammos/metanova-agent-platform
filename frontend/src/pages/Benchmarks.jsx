import { Fragment, useState, useEffect, useMemo, useCallback } from 'react';
import { GitCompare, Trash2, Loader, Square, FlaskConical, Search, X, Plus } from 'lucide-react';
import { useApi } from '../hooks/useApi';
import { api } from '../api/client';
import {
    PageHeader,
    StatCard,
    LoadingBar,
    EmptyState,
    ErrorBanner,
    RefreshButton,
    StatusBadge,
} from '../components/Shared';
import BenchmarkMonitor from '../components/BenchmarkMonitor';
import RunDetailPanel from '../components/benchmark/RunDetailPanel';
import ComparisonPanel from '../components/benchmark/ComparisonPanel';
import ErrorBoundary from '../components/ErrorBoundary';
import BenchmarkFilters from '../components/benchmarks/BenchmarkFilters';
import BenchmarkRunForm from '../components/benchmarks/BenchmarkRunForm';
import {
    ACTIVE_STATUSES,
    QUEUED_STATUSES,
    FINISHED_STATUSES,
    FAILED_STATUSES,
    normalizeStatus,
    fmtDate,
    duration,
    isStaleRun,
    runIssue,
    shortText,
    matchesFilter,
    matchesSearch,
} from '../utils/formatters';

export default function BenchmarksPage() {
    const { data, loading, error, refetch } = useApi(() => api.benchmarks.list({ limit: 100 }));
    const instances = useApi(() => api.instances.list());
    const minerVersions = useApi(() => api.miners.list());

    const [activeRunId, setActiveRunId] = useState(null);
    const [expandedRunId, setExpandedRunId] = useState(null);
    const [selectedRunIds, setSelectedRunIds] = useState([]);
    const [showCompare, setShowCompare] = useState(false);
    const [showForm, setShowForm] = useState(false);
    const [statusFilter, setStatusFilter] = useState('all');
    const [search, setSearch] = useState('');
    const [submitError, setSubmitError] = useState(null);
    const [submitLoading, setSubmitLoading] = useState(false);
    const [submitPhase, setSubmitPhase] = useState(null);
    const [stoppingId, setStoppingId] = useState(null);
    const [preflightSummary, setPreflightSummary] = useState(null);
    const [instanceId, setInstanceId] = useState('');
    const [epochNumber, setEpochNumber] = useState('');
    const [codeSource, setCodeSource] = useState('miner_version');
    const [minerVersionId, setMinerVersionId] = useState('');
    const [timeoutSeconds, setTimeoutSeconds] = useState('900');
    const [liveMetrics, setLiveMetrics] = useState({});
    const [page, setPage] = useState(1);
    const PAGE_SIZE = 10;

    const runs = useMemo(() => data?.runs ?? [], [data]);
    const totalRuns = data?.count || 0;
    const allInstances = instances.data?.instances || [];
    const activeInstances = useMemo(
        () => allInstances.filter((inst) => ['active', 'ready'].includes((inst.status || '').toLowerCase())),
        [allInstances]
    );
    const minerOptions = useMemo(
        () => minerVersions.data?.versions || [],
        [minerVersions.data]
    );

    // Map instance_id -> name for display in run history
    const instanceMap = useMemo(() => {
        const map = {};
        for (const inst of allInstances) {
            map[inst.id] = inst.name || `#${inst.id}`;
        }
        return map;
    }, [allInstances]);

    // Helper: resolve code source label for a run
    const codeLabel = useCallback((run) => {
        const src = run.preflight_results?.code_source;
        if (src === 'miner_version') {
            const mv = minerOptions.find((v) => v.id === run.miner_version_id);
            const name = mv?.name || run.preflight_results?.miner_version_name;
            return { text: name ? `Miner ${name}` : 'Miner', variant: 'info' };
        }
        if (src === 'instance') {
            return { text: 'Instance', variant: '' };
        }
        return { text: '—', variant: '' };
    }, [minerOptions]);

    const queuedRuns = useMemo(
        () => runs.filter((r) => QUEUED_STATUSES.has(normalizeStatus(r.status))),
        [runs]
    );
    const runningRuns = useMemo(
        () => runs.filter((r) => ACTIVE_STATUSES.has(normalizeStatus(r.status))),
        [runs]
    );
    const completedRuns = useMemo(
        () => runs.filter((r) => FINISHED_STATUSES.has(normalizeStatus(r.status))),
        [runs]
    );
    const failedRuns = useMemo(
        () => runs.filter((r) => FAILED_STATUSES.has(normalizeStatus(r.status))),
        [runs]
    );
    const issueRuns = useMemo(
        () => runs.filter((r) => Boolean(runIssue(r))),
        [runs]
    );

    const bestRun = useMemo(() => {
        if (completedRuns.length === 0) return null;
        return completedRuns.reduce((best, r) => {
            const avg = (r.pool_avg > 0 ? r.pool_avg : r.score) || 0;
            const bestAvg = (best.pool_avg > 0 ? best.pool_avg : best.score) || 0;
            return avg > bestAvg ? r : best;
        }, completedRuns[0]);
    }, [completedRuns]);
    const bestScore = bestRun ? (bestRun.pool_avg > 0 ? bestRun.pool_avg : bestRun.score) || null : null;

    const visibleRuns = useMemo(
        () => runs.filter((run) => matchesFilter(run, statusFilter) && matchesSearch(run, search)),
        [runs, statusFilter, search]
    );

    const totalPages = Math.max(1, Math.ceil(visibleRuns.length / PAGE_SIZE));
    const pagedRuns = useMemo(
        () => visibleRuns.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE),
        [visibleRuns, page]
    );

    // Reset to page 1 when filters or search change
    useEffect(() => { setPage(1); }, [statusFilter, search]);

    // If expanded run is not on the current page, close the detail panel
    useEffect(() => {
        if (expandedRunId == null) return;
        if (!pagedRuns.find((r) => r.id === expandedRunId)) setExpandedRunId(null);
    }, [pagedRuns, expandedRunId]);

    const hasTransientRuns = queuedRuns.length > 0 || runningRuns.length > 0;
    useEffect(() => {
        if (!hasTransientRuns) return undefined;
        const id = setInterval(() => refetch(), 7000);
        return () => clearInterval(id);
    }, [hasTransientRuns, refetch]);

    // Purge liveMetrics for runs that are no longer expanded — prevents unbounded growth
    useEffect(() => {
        setLiveMetrics((prev) => {
            if (Object.keys(prev).length === 0) return prev;
            if (expandedRunId == null) return {};
            const kept = prev[expandedRunId];
            if (Object.keys(prev).length === 1 && kept !== undefined) return prev;
            return kept !== undefined ? { [expandedRunId]: kept } : {};
        });
    }, [expandedRunId]);

    useEffect(() => {
        if (!activeRunId) return;
        const run = runs.find((r) => r.id === activeRunId);
        const status = normalizeStatus(run?.status);
        if (!run || (!ACTIVE_STATUSES.has(status) && !QUEUED_STATUSES.has(status))) {
            setActiveRunId(null);
        }
    }, [runs, activeRunId]);

    useEffect(() => {
        if (!showForm) return;
        if (!instanceId && activeInstances.length > 0) {
            setInstanceId(String(activeInstances[0].id));
        }
        if (codeSource === 'miner_version' && !minerVersionId && minerOptions.length > 0) {
            setMinerVersionId(String(minerOptions[0].id));
        }
    }, [
        showForm,
        instanceId,
        codeSource,
        minerVersionId,
        epochNumber,
        activeInstances,
        minerOptions,
    ]);

    async function handleRun(e) {
        e.preventDefault();
        const chosenInstanceId = Number(instanceId);
        const chosenEpochNumber = Number(epochNumber);
        const chosenMinerVersionId = minerVersionId ? Number(minerVersionId) : null;

        if (!chosenInstanceId || !chosenEpochNumber) {
            setSubmitError('Instance and epoch are required.');
            return;
        }
        if (codeSource === 'miner_version' && !chosenMinerVersionId) {
            setSubmitError('Select a miner version.');
            return;
        }

        setSubmitLoading(true);
        setSubmitError(null);
        setPreflightSummary(null);
        setSubmitPhase('preflight');

        try {
            const payload = {
                instance_id: chosenInstanceId,
                epoch_number: chosenEpochNumber,
                code_source: codeSource,
                timeout_seconds: Number(timeoutSeconds) || 1800,
            };
            if (codeSource === 'miner_version') payload.miner_version_id = chosenMinerVersionId;

            const preflight = await api.benchmarks.preflight(payload);
            setPreflightSummary(preflight);
            if (!preflight.passed) {
                setSubmitError('Preflight failed. Fix the checks before starting the benchmark.');
                return;
            }

            setSubmitPhase('launching');
            const run = await api.benchmarks.run(payload);
            setActiveRunId(run.id);
            setShowForm(false);
            refetch();
        } catch (err) {
            const msg = err.name === 'TimeoutError' || err.name === 'AbortError'
                ? 'Request timed out — the instance may be unreachable. Check the instance status and try again.'
                : err.message;
            setSubmitError(msg);
        } finally {
            setSubmitLoading(false);
            setSubmitPhase(null);
        }
    }

    const refreshAll = useCallback(() => {
        refetch();
        instances.refetch();
        minerVersions.refetch();
    }, [refetch, instances, minerVersions]);

    return (
        <div className="page">
            <PageHeader
                title="Benchmarks"
                subtitle="Monitor benchmark runs, logs, quality checks, and execution integrity"
            >
                <div style={{ display: 'flex', gap: 'var(--space-2)' }}>
                    <RefreshButton onClick={refreshAll} />
                    <button className="btn btn-primary btn-icon" onClick={() => setShowForm(!showForm)}>
                        {showForm ? <><X size={15} /> Cancel</> : <><Plus size={15} /> New Run</>}
                    </button>
                </div>
            </PageHeader>

            {error && <ErrorBanner errors={[error]} onRetry={refetch} />}
            {loading && <LoadingBar />}

            <div className="stat-grid">
                <StatCard label="Total Runs" value={totalRuns} />
                <StatCard label="Queued" value={queuedRuns.length} variant={queuedRuns.length > 0 ? 'warning' : ''} />
                <StatCard label="Running" value={runningRuns.length} variant={runningRuns.length > 0 ? 'info' : ''} />
                <StatCard label="Completed" value={completedRuns.length} variant={completedRuns.length > 0 ? 'success' : ''} />
                <StatCard label="Failed" value={failedRuns.length} variant={failedRuns.length > 0 ? 'error' : ''} />
                <StatCard
                    label={bestRun?.epoch_number ? `Best Avg (E${bestRun.epoch_number})` : 'Best Score'}
                    value={bestScore?.toFixed(4) ?? '—'}
                    variant="accent"
                    className="stat-card--highlight"
                />
            </div>

            <BenchmarkFilters
                runs={runs}
                runningRuns={runningRuns}
                queuedRuns={queuedRuns}
                completedRuns={completedRuns}
                failedRuns={failedRuns}
                issueRuns={issueRuns}
                statusFilter={statusFilter}
                setStatusFilter={setStatusFilter}
                search={search}
                setSearch={setSearch}
                hasTransientRuns={hasTransientRuns}
            />

            {showForm && (
                <BenchmarkRunForm
                    activeInstances={activeInstances}
                    minerOptions={minerOptions}
                    instanceId={instanceId}
                    setInstanceId={setInstanceId}
                    epochNumber={epochNumber}
                    setEpochNumber={setEpochNumber}
                    codeSource={codeSource}
                    setCodeSource={setCodeSource}
                    minerVersionId={minerVersionId}
                    setMinerVersionId={setMinerVersionId}
                    timeoutSeconds={timeoutSeconds}
                    setTimeoutSeconds={setTimeoutSeconds}
                    submitLoading={submitLoading}
                    submitPhase={submitPhase}
                    submitError={submitError}
                    preflightSummary={preflightSummary}
                    onSubmit={handleRun}
                />
            )}

            {activeRunId && (
                <div style={{ marginTop: 'var(--space-4)' }}>
                    <BenchmarkMonitor runId={activeRunId} onComplete={() => { refetch(); setActiveRunId(null); }} />
                </div>
            )}

            {!loading && runs.length === 0 ? (
                <EmptyState icon={<FlaskConical size={28} />} text="No benchmark runs yet" />
            ) : (
                <div className="card" style={{ marginTop: 'var(--space-4)' }}>
                    <div className="card-header">
                        <span className="card-title">Run History</span>
                        <div style={{ display: 'flex', gap: 'var(--space-2)', alignItems: 'center' }}>
                            {selectedRunIds.length >= 2 && (
                                <button
                                    className="btn btn-sm btn-primary btn-icon"
                                    onClick={() => setShowCompare(true)}
                                >
                                    <GitCompare size={14} /> Compare ({selectedRunIds.length})
                                </button>
                            )}
                            {selectedRunIds.length > 0 && (
                                <button
                                    className="btn btn-sm btn-icon"
                                    style={{ background: 'var(--error)', color: '#fff', border: 'none' }}
                                    onClick={async () => {
                                        if (!confirm(`Delete ${selectedRunIds.length} benchmark run(s)? This cannot be undone.`)) return;
                                        try {
                                            await api.benchmarks.deleteBatch(selectedRunIds);
                                            setSelectedRunIds([]);
                                            setExpandedRunId(null);
                                            refetch();
                                        } catch (err) {
                                            alert(`Delete failed: ${err.message}`);
                                        }
                                    }}
                                >
                                    <Trash2 size={14} /> Delete ({selectedRunIds.length})
                                </button>
                            )}
                            {selectedRunIds.length > 0 && (
                                <button
                                    className="btn btn-sm btn-ghost"
                                    onClick={() => setSelectedRunIds([])}
                                >
                                    Clear
                                </button>
                            )}
                            <span className="mono" style={{ color: 'var(--text-muted)' }}>
                                {visibleRuns.length} run{visibleRuns.length !== 1 ? 's' : ''}{visibleRuns.length !== runs.length ? ` (filtered from ${runs.length})` : ''}
                            </span>
                        </div>
                    </div>
                    {visibleRuns.length === 0 ? (
                        <EmptyState icon={<Search size={28} />} text="No runs match the selected filters" />
                    ) : (
                        <>
                            {totalPages > 1 && (
                                <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', padding: 'var(--space-2) var(--space-4)', borderBottom: '1px solid var(--border)' }}>
                                    <button
                                        className="btn btn-sm btn-ghost"
                                        onClick={() => setPage((p) => Math.max(1, p - 1))}
                                        disabled={page === 1}
                                    >
                                        ← Prev
                                    </button>
                                    <span className="mono" style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)', minWidth: 80, textAlign: 'center' }}>
                                        {page} / {totalPages}
                                    </span>
                                    <button
                                        className="btn btn-sm btn-ghost"
                                        onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                                        disabled={page === totalPages}
                                    >
                                        Next →
                                    </button>
                                </div>
                            )}
                            <div className="table-wrapper">
                                <table className="data-table">
                                    <thead>
                                        <tr>
                                            <th style={{ width: 32 }}></th>
                                            <th>ID</th>
                                            <th>Instance</th>
                                            <th>Epoch</th>
                                            <th>Code</th>
                                            <th>Status</th>
                                            <th>Score</th>
                                            <th>Molecules</th>
                                            <th>Started</th>
                                            <th>Duration</th>
                                            <th>Issue</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {pagedRuns.map((run) => {
                                            const issue = runIssue(run);
                                            const stale = isStaleRun(run);
                                            const live = liveMetrics[run.id];
                                            const liveScore = live?.poolAvg > 0 ? live.poolAvg : null;
                                            const displayScore = liveScore ?? (run.pool_avg > 0 ? run.pool_avg : run.score > 0 ? run.score : null);
                                            const displayMols = live?.molecules ?? run.molecules_processed;
                                            return (
                                                <Fragment key={run.id}>
                                                    <tr
                                                        className={`table-row-clickable ${expandedRunId === run.id ? 'expanded' : ''}`}
                                                        onClick={() => setExpandedRunId(expandedRunId === run.id ? null : run.id)}
                                                        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setExpandedRunId(expandedRunId === run.id ? null : run.id); } }}
                                                        tabIndex={0}
                                                        role="button"
                                                    >
                                                        <td onClick={(e) => e.stopPropagation()}>
                                                            <input
                                                                type="checkbox"
                                                                checked={selectedRunIds.includes(run.id)}
                                                                onChange={(e) => {
                                                                    setSelectedRunIds((prev) =>
                                                                        e.target.checked
                                                                            ? [...prev.filter((id) => id !== run.id), run.id]
                                                                            : prev.filter((id) => id !== run.id)
                                                                    );
                                                                }}
                                                            />
                                                        </td>
                                                        <td className="mono">#{run.id}</td>
                                                        <td className="mono" style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)' }}>
                                                            {instanceMap[run.instance_id] || (run.instance_id ? `#${run.instance_id}` : '—')}
                                                        </td>
                                                        <td className="mono">{run.epoch_number ?? '—'}</td>
                                                        <td>{(() => { const c = codeLabel(run); return <span className={`badge ${c.variant}`}>{c.text}</span>; })()}</td>
                                                        <td>
                                                            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                                                                <StatusBadge status={run.status} />
                                                                {ACTIVE_STATUSES.has(normalizeStatus(run.status)) && (
                                                                    <button
                                                                        className="btn btn-sm"
                                                                        style={{
                                                                            background: 'var(--error)',
                                                                            color: '#fff',
                                                                            border: 'none',
                                                                            padding: '2px 8px',
                                                                            fontSize: '11px',
                                                                            borderRadius: '4px',
                                                                            cursor: stoppingId === run.id ? 'wait' : 'pointer',
                                                                            opacity: stoppingId === run.id ? 0.6 : 1,
                                                                        }}
                                                                        disabled={stoppingId === run.id}
                                                                        onClick={async (e) => {
                                                                            e.stopPropagation();
                                                                            if (!confirm(`Stop benchmark run #${run.id}? The container will be killed.`)) return;
                                                                            setStoppingId(run.id);
                                                                            try {
                                                                                await api.benchmarks.stop(run.id);
                                                                                refetch();
                                                                            } catch (err) {
                                                                                alert(`Stop failed: ${err.message}`);
                                                                            } finally {
                                                                                setStoppingId(null);
                                                                            }
                                                                        }}
                                                                    >
                                                                        {stoppingId === run.id ? <Loader size={14} className="spin" /> : <><Square size={12} /> Stop</>}
                                                                    </button>
                                                                )}
                                                            </div>
                                                        </td>
                                                        <td className="mono" style={{ color: displayScore > 0 ? 'var(--accent)' : 'var(--text-muted)' }}>
                                                            {displayScore?.toFixed(4) ?? '—'}
                                                        </td>
                                                        <td className="mono">{displayMols?.toLocaleString() ?? '—'}</td>
                                                        <td>{fmtDate(run.started_at)}</td>
                                                        <td className="mono">{duration(run.started_at, run.completed_at)}</td>
                                                        <td className="mono" style={{ color: issue ? (stale ? 'var(--warning)' : 'var(--error)') : 'var(--text-muted)' }}>
                                                            {issue ? shortText(issue, 70) : '—'}
                                                        </td>
                                                    </tr>
                                                    {expandedRunId === run.id && (
                                                        <tr>
                                                            <td colSpan={11} style={{ padding: 0 }}>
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
                        </>
                    )}
                </div>
            )}
            {showCompare && selectedRunIds.length >= 2 && (
                <ComparisonPanel
                    runIds={selectedRunIds}
                    onClose={() => setShowCompare(false)}
                />
            )}
        </div>
    );
}
