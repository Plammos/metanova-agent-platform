import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../api/client';

export default function LogViewer({ runId, isRunning = false }) {
    const [logs, setLogs] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    const [filter, setFilter] = useState('all');
    const [source, setSource] = useState('all');
    const [autoScroll, setAutoScroll] = useState(true);
    const logRef = useRef(null);
    const pollRef = useRef(null);

    const fetchLogs = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            const data = await api.benchmarks.logs(runId, { source, level: filter });
            setLogs(data);
        } catch (e) {
            setError(e.message);
        } finally {
            setLoading(false);
        }
    }, [runId, filter, source]);

    useEffect(() => { fetchLogs(); }, [fetchLogs]);

    // Auto-poll logs every 30 seconds when run is active
    useEffect(() => {
        if (!isRunning) return;
        pollRef.current = setInterval(() => {
            fetchLogs();
        }, 30000); // 30 seconds
        return () => {
            if (pollRef.current) clearInterval(pollRef.current);
        };
    }, [isRunning, fetchLogs]);

    useEffect(() => {
        if (autoScroll && logRef.current) {
            logRef.current.scrollTop = logRef.current.scrollHeight;
        }
    }, [logs, autoScroll]);

    const levelColor = (level) => {
        switch (level) {
            case 'error': return 'var(--error)';
            case 'warning': return 'var(--warning)';
            default: return 'var(--text-secondary)';
        }
    };

    const levelIcon = (level) => {
        switch (level) {
            case 'error': return '✖';
            case 'warning': return '⚠';
            default: return '›';
        }
    };

    const errorCount = logs?.entries?.filter((e) => e.level === 'error').length ?? 0;
    const warnCount = logs?.entries?.filter((e) => e.level === 'warning').length ?? 0;

    return (
        <div className="log-viewer">
            <div className="log-toolbar">
                <div className="log-filters">
                    {['all', 'error', 'warning', 'info'].map((lvl) => (
                        <button
                            key={lvl}
                            className={`log-filter-btn ${filter === lvl ? 'active' : ''}`}
                            onClick={() => setFilter(lvl)}
                            style={filter === lvl ? {
                                borderColor: lvl === 'error'
                                    ? 'var(--error)'
                                    : lvl === 'warning'
                                        ? 'var(--warning)'
                                        : 'var(--accent)',
                            } : {}}
                        >
                            {lvl === 'error' && `✖ Errors (${errorCount})`}
                            {lvl === 'warning' && `⚠ Warnings (${warnCount})`}
                            {lvl === 'info' && '› Info'}
                            {lvl === 'all' && `All (${logs?.total ?? 0})`}
                        </button>
                    ))}
                </div>
                <div className="log-source-tabs">
                    {['all', 'main', 'exploit'].map((src) => (
                        <button
                            key={src}
                            className={`log-filter-btn ${source === src ? 'active' : ''}`}
                            onClick={() => setSource(src)}
                        >
                            {src === 'all' ? 'All Sources' : src === 'main' ? 'Miner Log' : 'Exploit Worker'}
                        </button>
                    ))}
                </div>
            </div>

            {error && <div className="log-error">⚠ {error}</div>}

            <div className="log-terminal" ref={logRef}>
                {loading && !logs && <div className="log-loading">Loading logs…</div>}
                {logs && logs.entries.length === 0 && (
                    <div className="log-empty">No log entries match the current filter.</div>
                )}
                {logs?.entries.map((entry, i) => (
                    <div key={`${entry.line}-${i}`} className={`log-line log-${entry.level}`}>
                        <span className="log-icon" style={{ color: levelColor(entry.level) }}>
                            {levelIcon(entry.level)}
                        </span>
                        <span className="log-source">[{entry.source}]</span>
                        <span className="log-message">{entry.message}</span>
                    </div>
                ))}
            </div>

            <div className="log-footer">
                <span className="log-count">{logs?.filtered ?? 0} / {logs?.total ?? 0} entries</span>
                <label className="log-auto-scroll">
                    <input
                        type="checkbox"
                        checked={autoScroll}
                        onChange={(e) => setAutoScroll(e.target.checked)}
                    />
                    Auto-scroll
                </label>
                <button className="btn btn-sm" onClick={fetchLogs} disabled={loading}>
                    ↻ Refresh
                </button>
            </div>
        </div>
    );
}
