import { useEffect, useRef } from 'react';
import { useWebSocket } from '../hooks/useWebSocket';
import { api } from '../api/client';
import { CheckCircle, AlertTriangle, Square } from 'lucide-react';

// TODO: When backend MonitorService is implemented, update to process real payload fields:
// {run_id, status, pool_avg, pool_max, iteration_count, elapsed_seconds, message}
export default function BenchmarkMonitor({ runId, onComplete }) {
    const wsUrl = runId ? api.getWsUrl(runId) : null;
    const { data, status, error, connect, disconnect } = useWebSocket(wsUrl);
    const didCompleteRef = useRef(false);

    const progressPct = data?.progress_pct ?? 0;
    const isRunning = status === 'connected' && data?.status === 'running';
    const isCompleted = data?.status === 'completed' || status === 'completed';

    useEffect(() => {
        if (!runId) return;
        if (status === 'disconnected') connect();
    }, [runId, status, connect]);

    useEffect(() => {
        if (!isCompleted || !onComplete || didCompleteRef.current) return;
        didCompleteRef.current = true;
        onComplete();
    }, [isCompleted, onComplete]);

    useEffect(() => {
        if (!isCompleted) didCompleteRef.current = false;
    }, [isCompleted]);

    return (
        <div className="card">
            <div className="card-header">
                <span className="card-title">Live Monitor</span>
                <span className={`badge ${isRunning ? 'info' : isCompleted ? 'success' : 'neutral'}`}>
                    {status}
                </span>
            </div>

            {!isRunning && !isCompleted && (
                <div className="monitor-controls">
                    <button className="btn btn-primary" onClick={connect} disabled={!runId}>
                        ▶ Connect to Run #{runId || '—'}
                    </button>
                </div>
            )}

            {isRunning && (
                <>
                    <div className="monitor-progress">
                        <div className="monitor-progress-label">
                            <span>Progress</span>
                            <span className="mono">{progressPct}%</span>
                        </div>
                        <div className="monitor-bar">
                            <div className="monitor-bar-fill" style={{ transform: `scaleX(${progressPct / 100})` }} />
                        </div>
                    </div>

                    <div className="stat-grid" style={{ marginTop: 'var(--space-3)' }}>
                        <div className="stat-card">
                            <div className="stat-label">GPU Util</div>
                            <div className="stat-value info">{data?.gpu_utilization?.toFixed(1) ?? '—'}%</div>
                        </div>
                        <div className="stat-card">
                            <div className="stat-label">Molecules</div>
                            <div className="stat-value accent">{data?.molecules_processed ?? 0}</div>
                        </div>
                        <div className="stat-card">
                            <div className="stat-label">Iteration</div>
                            <div className="stat-value">{data?.iteration ?? 0}/{data?.total ?? 100}</div>
                        </div>
                    </div>

                    <button className="btn btn-secondary" onClick={disconnect} style={{ marginTop: 'var(--space-3)' }}>
                        <Square size={14} style={{ marginRight: 4 }} /> Disconnect
                    </button>
                </>
            )}

            {isCompleted && (
                <div className="empty-state">
                    <div className="empty-state-icon"><CheckCircle size={28} /></div>
                    <div className="empty-state-text">Benchmark run completed</div>
                </div>
            )}

            {error && (
                <div style={{ color: 'var(--error)', padding: 'var(--space-3)', fontSize: 'var(--text-sm)' }}>
                    <AlertTriangle size={14} style={{ marginRight: 4 }} /> {error}
                </div>
            )}
        </div>
    );
}
