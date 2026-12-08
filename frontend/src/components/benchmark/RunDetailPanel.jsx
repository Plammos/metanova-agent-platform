import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FileJson, AlertTriangle, XCircle, AlertCircle, Lightbulb, Table, Terminal, Dna, Info, X } from 'lucide-react';
import { api } from '../../api/client';
import { useFocusTrap } from '../../hooks/useFocusTrap';
import { LoadingBar, StatCard } from '../Shared';
import { convergenceIndicator, dupRateColor, duration, parseDate, totalFromIterations } from '../../utils/formatters';
import LogViewer from './LogViewer';
import { RunHealthCard } from './AnalyticsCharts';
import FingerprintHealthCard from './FingerprintHealthCard';
import FingerprintChart from './FingerprintChart';
import NarrativeChart from './NarrativeChart';
import DecompositionChart from './DecompositionChart';
import EfficiencyPanel from './EfficiencyPanel';
import IterationsTable from './IterationsTable';
import ErrorBoundary from '../ErrorBoundary';

function InputModal({ data, onClose }) {
    const focusTrapRef = useFocusTrap(true);
    return (
        <div className="modal-overlay" onClick={onClose} role="dialog" aria-modal="true" aria-label="Input snapshot">
            <div className="modal-content" ref={focusTrapRef} onClick={(e) => e.stopPropagation()}>
                <div className="modal-header">
                    <span className="card-title"><FileJson size={16} style={{ verticalAlign: 'middle', marginRight: 6 }} />Input Snapshot (input.json)</span>
                    <button className="btn btn-sm btn-ghost btn-icon" onClick={onClose}><X size={16} /></button>
                </div>
                {data ? (
                    <pre className="modal-code">{JSON.stringify(data, null, 2)}</pre>
                ) : (
                    <div style={{ padding: 'var(--space-4)', color: 'var(--text-muted)', textAlign: 'center' }}>
                        <AlertTriangle size={16} style={{ verticalAlign: 'middle', marginRight: 6 }} />Input snapshot not available for this run.<br />
                        <span style={{ fontSize: 'var(--text-xs)' }}>
                            Only runs started after this feature was added will have snapshot data.
                        </span>
                    </div>
                )}
            </div>
        </div>
    );
}

export default function RunDetailPanel({ run, onLiveData }) {
    const [detail, setDetail] = useState(null);
    const [loading, setLoading] = useState(true);
    const [tab, setTab] = useState('overview');
    const [showInput, setShowInput] = useState(false);
    const [lastUpdate, setLastUpdate] = useState(null);

    // Stable ref for onLiveData to avoid infinite re-render loops
    // (inline arrow functions get new references every render)
    const onLiveDataRef = useRef(onLiveData);
    onLiveDataRef.current = onLiveData;

    // AbortController ref — cancels in-flight fetch before firing the next one
    const abortRef = useRef(null);

    const TERMINAL_STATUSES = ['completed', 'failed', 'archived'];
    const isTerminal = TERMINAL_STATUSES.includes((run.status || '').toLowerCase());
    const isActive = ['deploying', 'running', 'scoring', 'validating', 'preflight'].includes(
        (run.status || '').toLowerCase()
    );

    const fetchDetail = useCallback(async () => {
        // Cancel any previous in-flight request so responses don't pile up in memory
        abortRef.current?.abort();
        abortRef.current = new AbortController();
        try {
            const d = await api.benchmarks.detail(run.id, abortRef.current.signal);
            setDetail(d);
            setLastUpdate(Date.now());
        } catch (err) {
            if (err.name === 'AbortError') return;
        }
        setLoading(false);
    }, [run.id]);

    // Cancel any pending fetch on unmount
    useEffect(() => {
        return () => abortRef.current?.abort();
    }, []);

    useEffect(() => {
        fetchDetail();
    }, [fetchDetail]);

    useEffect(() => {
        if (!isActive || isTerminal) return undefined;
        const id = setInterval(fetchDetail, 30000);
        return () => clearInterval(id);
    }, [isActive, isTerminal, fetchDetail]);

    // Emit live metrics to parent for row synchronization (active runs only)
    // Terminal runs use DB values which are authoritative — don't override
    useEffect(() => {
        if (!onLiveDataRef.current || !detail || isTerminal) return;
        const iters = detail.iterations ?? [];
        let lastScored = null;
        for (let i = iters.length - 1; i >= 0; i--) {
            if (iters[i].pool_avg > 0 || iters[i].pool_max > 0) { lastScored = iters[i]; break; }
        }
        const best = lastScored || iters[iters.length - 1];
        const avg = best?.pool_avg ?? 0;
        const max = best?.pool_max ?? 0;
        // Use mol_scored (GPU-processed) for consistency with list view's molecules_processed
        const scoredMols = totalFromIterations(iters, 'mol_scored');
        const mols = scoredMols > 0 ? scoredMols : totalFromIterations(iters, 'mol_generated');
        onLiveDataRef.current({
            poolAvg: avg > 0 ? avg : null,
            poolMax: max > 0 ? max : null,
            iterCount: iters.length || null,
            molecules: mols > 0 ? mols : null,
        });
    }, [detail, isTerminal]);

    const computedStats = useMemo(() => {
        if (loading || !detail) return null;
        const iters = detail?.iterations ?? [];
        // Filter out trailing zero-score iterations (incomplete due to timeout)
        const scoredIters = (() => {
            const arr = [...iters];
            while (arr.length > 0 && arr[arr.length - 1].pool_avg <= 0 && arr[arr.length - 1].pool_max <= 0) arr.pop();
            return arr.length > 0 ? arr : iters;
        })();
        // Use the last iteration with actual scored data (skip trailing zero-score in-progress ones)
        const lastIter = scoredIters[scoredIters.length - 1] || iters[iters.length - 1];
        const conv = convergenceIndicator(iters);

        // Use mol_scored (GPU-processed) as primary — consistent with list view's molecules_processed
        // mol_generated can be 3-5x higher for C-series (includes pre-filtered molecules)
        const scoredTotal = totalFromIterations(iters, 'mol_scored');
        const iterMols = scoredTotal > 0 ? scoredTotal : totalFromIterations(iters, 'mol_generated');
        const totalMols = iterMols > 0 ? iterMols : (run.molecules_processed ?? 0);

        const totalTime = lastIter?.total_time_s ?? 0;
        // Fallback: if total_time_s is 0 (X-series), use run wall-clock duration
        const wallClockSec = run.started_at && run.completed_at
            ? Math.max(0, (parseDate(run.completed_at).getTime() - parseDate(run.started_at).getTime()) / 1000)
            : 0;
        const effectiveTime = totalTime > 0 ? totalTime : wallClockSec;
        const molPerSec = effectiveTime > 0 && totalMols > 0 ? (totalMols / effectiveTime).toFixed(1) : '—';
        const elapsed = run.started_at ? Math.max(0, Math.floor((Date.now() - parseDate(run.started_at).getTime()) / 1000)) : 0;
        const storedTimeout = run.timeout_seconds || detail?.run?.timeout_seconds;
        const actualDuration = run.started_at && run.completed_at
            ? Math.max(0, Math.round((parseDate(run.completed_at).getTime() - parseDate(run.started_at).getTime()) / 1000))
            : null;
        const timeout = isActive
            ? (storedTimeout || 1800)
            : (actualDuration && storedTimeout && actualDuration < storedTimeout * 0.9
                ? actualDuration
                : storedTimeout || actualDuration || 1800);
        const remaining = isActive ? Math.max(0, timeout - elapsed) : null;
        const remainingStr = remaining != null
            ? `${Math.floor(remaining / 60)}m ${remaining % 60}s`
            : '—';

        const pfr = run.preflight_results || detail?.run?.preflight_results;
        const codeSource = pfr?.code_source ?? '—';

        // Use last scored iteration's dup_ratio directly (more reliable than reconstructed totals,
        // which break for X-series where mol_seen_before is derived from cumulative mol_scored * dup_ratio)
        const lastDupIter = [...scoredIters].reverse().find(it => it.dup_ratio > 0) || lastIter;
        const dupRate = lastDupIter?.dup_ratio != null ? (lastDupIter.dup_ratio * 100).toFixed(1) : 0;
        const totalDups = 0; // kept for interface compat

        return { iters, scoredIters, lastIter, conv, totalMols, molPerSec, timeout, remaining, remainingStr, codeSource, totalDups, dupRate };
    }, [detail, run, isActive]);

    if (!computedStats) return <LoadingBar />;

    const { iters, scoredIters, lastIter, conv, totalMols, molPerSec, timeout, remaining, remainingStr, codeSource, totalDups, dupRate } = computedStats;

    return (
        <div className="run-detail-panel">
            {(detail?.errors > 0 || detail?.warnings > 0) && (
                <div className="run-alert-banner">
                    {detail.errors > 0 && (
                        <span className="run-alert error">
                            <XCircle size={14} style={{ verticalAlign: 'middle', marginRight: 4 }} />{detail.errors} error{detail.errors > 1 ? 's' : ''}
                        </span>
                    )}
                    {detail.warnings > 0 && (
                        <span className="run-alert warning">
                            <AlertTriangle size={14} style={{ verticalAlign: 'middle', marginRight: 4 }} />{detail.warnings} warning{detail.warnings > 1 ? 's' : ''}
                        </span>
                    )}
                </div>
            )}

            {detail?.issues?.length > 0 && (
                <div className="issues-panel">
                    <div className="card-title" style={{ marginBottom: 'var(--space-2)' }}><AlertCircle size={16} style={{ verticalAlign: 'middle', marginRight: 6 }} />Detected Issues</div>
                    {detail.issues.map((issue) => (
                        <div key={issue.category} className="issue-item">
                            <div className="issue-header">
                                <span className={`badge ${issue.category.includes('oom') ? 'error' : issue.category.includes('scoring') ? 'warning' : 'info'}`}>
                                    {issue.category.replace(/_/g, ' ').toUpperCase()}
                                </span>
                                <span className="issue-count">×{issue.count}</span>
                            </div>
                            <div className="issue-detail mono">{issue.detail}</div>
                            {issue.suggestion && (
                                <div className="issue-suggestion"><Lightbulb size={14} style={{ verticalAlign: 'middle', marginRight: 4 }} />{issue.suggestion}</div>
                            )}
                        </div>
                    ))}
                </div>
            )}

            {/* Group 1 — Performance: large cards, maximum visual weight */}
            <div className="stat-grid stat-grid--performance" style={{ marginBottom: 'var(--space-3)' }}>
                <StatCard
                    label="Avg Score"
                    value={(() => {
                        // DB values are authoritative for completed runs
                        const dbScore = run.pool_avg > 0 ? run.pool_avg : run.score > 0 ? run.score : null;
                        const iterScore = lastIter?.pool_avg > 0 ? lastIter.pool_avg : null;
                        const displayScore = isTerminal ? (dbScore ?? iterScore) : (iterScore ?? dbScore);
                        return displayScore != null ? displayScore.toFixed(4) : '—';
                    })()}
                    variant="accent"
                />
                <StatCard
                    label="Pool Max"
                    value={(() => {
                        const dbMax = run.pool_max > 0 ? run.pool_max : null;
                        const iterMax = lastIter?.pool_max > 0 ? lastIter.pool_max : null;
                        const displayMax = isTerminal ? (dbMax ?? iterMax) : (iterMax ?? dbMax);
                        return displayMax != null ? displayMax.toFixed(4) : '—';
                    })()}
                    variant="accent"
                />
                <StatCard
                    label="Molecules"
                    value={(() => {
                        const dbMols = run.molecules_processed > 0 ? run.molecules_processed : null;
                        const iterMols = totalMols > 0 ? totalMols : null;
                        // For terminal runs, use the larger of DB vs iter-computed (DB may undercount for partial parses)
                        const displayMols = Math.max(dbMols || 0, iterMols || 0);
                        return displayMols > 0 ? displayMols.toLocaleString() : '—';
                    })()}
                    variant="info"
                />
            </div>

            {/* Group 2+3 — Execution + Config combined for compactness */}
            <div className="stat-grid stat-grid--compact" style={{ marginBottom: 'var(--space-4)' }}>
                <StatCard label="Duration" value={duration(run.started_at, run.completed_at || (isActive ? new Date().toISOString() : null))} />
                <StatCard label="Iterations" value={isTerminal ? (run.iteration_count || iters.length || '—') : (iters.length || run.iteration_count || '—')} />
                <StatCard label="Mol/s" value={molPerSec} variant="info" />
                <StatCard
                    label="Dup Rate"
                    value={<span style={{ color: dupRateColor(totalDups, totalMols) }}>{dupRate}%</span>}
                />
                <StatCard label="Epoch" value={run.epoch_number ?? '—'} />
                <StatCard label="Timeout" value={`${Math.floor(timeout / 60)}min`} />
                <StatCard label="Code Source" value={<span className="badge info">{codeSource}</span>} />
                {isActive && (
                    <StatCard
                        label="Remaining"
                        value={remainingStr}
                        variant={remaining != null && remaining < 120 ? 'error' : ''}
                    />
                )}
                {(() => {
                    const phase = iters.find(it => it.phase && it.phase !== '')?.phase;
                    return phase ? <StatCard label="Algorithm" value={<span className="badge info">{phase}</span>} /> : null;
                })()}
            </div>

            {/* Narrative Chart — central, replaces ScoreChart + StrategyTimeline + PopulationChart */}
            <NarrativeChart iterations={scoredIters} />

            {/* Decomposition + Efficiency side by side */}
            <div className="chart-grid-2">
                <DecompositionChart iterations={scoredIters} />
                <EfficiencyPanel iterations={scoredIters} />
            </div>

            {/* Compact health summary */}
            <RunHealthCard iterations={scoredIters} dupRate={dupRate} molPerSec={molPerSec} />

            {run.error_message && (
                <div className={`run-error-detail ${run.status === 'completed' ? 'warning' : ''}`}>
                    <strong>{run.status === 'completed' ? <><Info size={14} style={{ verticalAlign: 'middle', marginRight: 4 }} />Note:</> : 'Error:'}</strong> {run.error_message}
                </div>
            )}

            <div className="detail-tabs">
                {['overview', 'logs', 'fingerprint'].map((t) => (
                    <button
                        key={t}
                        className={`detail-tab ${tab === t ? 'active' : ''}`}
                        onClick={() => setTab(t)}
                    >
                        {t === 'overview' ? <><Table size={14} style={{ verticalAlign: 'middle', marginRight: 4 }} />Iterations</> : t === 'fingerprint' ? <><Dna size={14} style={{ verticalAlign: 'middle', marginRight: 4 }} />Fingerprint</> : <><Terminal size={14} style={{ verticalAlign: 'middle', marginRight: 4 }} />Logs</>}
                    </button>
                ))}
                <button
                    className="detail-tab"
                    onClick={() => setShowInput(true)}
                    title="View the exact input.json used for this run"
                >
                    <FileJson size={14} style={{ verticalAlign: 'middle', marginRight: 4 }} />Input
                </button>
                {isActive && lastUpdate && (
                    <span className="mono" style={{ marginLeft: 'auto', fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
                        Updated {Math.floor((Date.now() - lastUpdate) / 1000)}s ago · Live <span className="live-indicator-dot" />
                    </span>
                )}
            </div>

            {tab === 'overview' && (
                <div className="iterations-table-wrap">
                    {iters.length === 0 ? (
                        <div className="log-empty">No iteration data available.</div>
                    ) : (
                        <ErrorBoundary>
                            <IterationsTable iterations={scoredIters} />
                        </ErrorBoundary>
                    )}
                </div>
            )}

            {tab === 'logs' && <LogViewer runId={run.id} isRunning={run?.status?.toLowerCase() === 'running'} />}

            {tab === 'fingerprint' && (
                <div>
                    <FingerprintHealthCard iterations={scoredIters} />
                    <FingerprintChart iterations={scoredIters} />
                    {!scoredIters?.some(it =>
                        it.exploit_composite_avg != null || it.exploit_morgan_avg != null ||
                        it.exploit_fcfp_avg != null || it.synthon_sim != null
                    ) && (
                        <div style={{ color: 'rgba(255,255,255,0.4)', textAlign: 'center', padding: 40, fontSize: 13 }}>
                            No fingerprint data available for this miner type.
                            <br />
                            <span style={{ fontSize: 11 }}>Fingerprint metrics are logged by V-series miners with exploit mode.</span>
                        </div>
                    )}
                </div>
            )}

            {showInput && (
                <InputModal
                    data={detail?.input_snapshot}
                    onClose={() => setShowInput(false)}
                />
            )}

        </div>
    );
}
