export default function BenchmarkFilters({
    runs, runningRuns, queuedRuns, completedRuns, failedRuns, issueRuns,
    statusFilter, setStatusFilter, search, setSearch, hasTransientRuns,
}) {
    return (
        <div className="card" style={{ marginTop: 'var(--space-4)' }}>
            <div className="benchmark-toolbar">
                <div className="benchmark-filters">
                    {[
                        { key: 'all', label: `All (${runs.length})` },
                        { key: 'active', label: `Active (${runningRuns.length})` },
                        { key: 'queued', label: `Queued (${queuedRuns.length})` },
                        { key: 'completed', label: `Completed (${completedRuns.length})` },
                        { key: 'failed', label: `Failed (${failedRuns.length})` },
                        { key: 'issues', label: `Issues (${issueRuns.length})` },
                    ].map((item) => (
                        <button
                            key={item.key}
                            className={`filter-chip ${statusFilter === item.key ? 'active' : ''}`}
                            onClick={() => setStatusFilter(item.key)}
                        >
                            {item.label}
                        </button>
                    ))}
                </div>
                <input
                    className="form-input benchmark-search"
                    placeholder="Search by run id, epoch, status, issue..."
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                />
            </div>
            {hasTransientRuns && (
                <div className="benchmark-hint">
                    Live refresh enabled while queued/running runs exist.
                </div>
            )}
        </div>
    );
}
