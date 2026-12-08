/**
 * Shared formatting and utility functions for benchmark and miner pages.
 */

const ACTIVE_STATUSES = new Set(['deploying', 'running', 'scoring', 'validating']);
const QUEUED_STATUSES = new Set(['preflight']);
const FINISHED_STATUSES = new Set(['completed', 'archived']);
const FAILED_STATUSES = new Set(['failed']);

function normalizeStatus(status) {
    return (status || '').toLowerCase();
}

function fmtDate(d) {
    if (!d) return '—';
    try {
        return new Date(d).toLocaleString('en-GB', {
            day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit',
        });
    } catch {
        return d;
    }
}

function parseDate(d) {
    if (!d) return new Date(0);
    try {
        return new Date(d);
    } catch {
        return new Date(0);
    }
}

function duration(a, b) {
    if (!a || !b) return '—';
    const ms = Math.abs(new Date(b) - new Date(a));
    const s = Math.floor(ms / 1000);
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    if (m < 60) return `${m}m ${s % 60}s`;
    return `${Math.floor(m / 60)}h ${m % 60}m`;
}

function staleLimitMinutes(status) {
    const s = normalizeStatus(status);
    switch (s) {
        case 'preflight': return 5;
        case 'deploying': return 5;
        case 'running': return 60;
        case 'scoring': return 30;
        case 'validating': return 30;
        default: return null;
    }
}

function isStaleRun(run) {
    const limit = staleLimitMinutes(run.status);
    if (limit == null || !run.started_at) return false;
    const ago = (Date.now() - new Date(run.started_at).getTime()) / 60000;
    return ago > limit;
}

function runIssue(run) {
    const status = normalizeStatus(run.status);
    if (status === 'failed') return run.error_message || 'Run failed';
    if (isStaleRun(run)) return `Stale — stuck in ${run.status}`;
    return null;
}

function shortText(text, maxLen = 80) {
    if (!text) return '';
    return text.length > maxLen ? text.slice(0, maxLen - 1) + '…' : text;
}

function matchesFilter(run, filter) {
    if (filter === 'all') return true;
    const s = normalizeStatus(run.status);
    if (filter === 'active') return ACTIVE_STATUSES.has(s);
    if (filter === 'queued') return QUEUED_STATUSES.has(s);
    if (filter === 'completed') return FINISHED_STATUSES.has(s);
    if (filter === 'failed') return FAILED_STATUSES.has(s);
    if (filter === 'issues') return Boolean(runIssue(run));
    return true;
}

function matchesSearch(run, query) {
    if (!query) return true;
    const q = query.toLowerCase();
    const issue = runIssue(run);
    return (
        String(run.id).includes(q)
        || String(run.epoch_number).includes(q)
        || (run.status || '').toLowerCase().includes(q)
        || (issue || '').toLowerCase().includes(q)
    );
}

function convergenceIndicator(iterations) {
    if (!iterations || iterations.length < 2) return { icon: '—', label: 'N/A', color: 'var(--text-muted)' };
    const last = iterations[iterations.length - 1].pool_max;
    const prev = iterations[iterations.length - 2].pool_max;
    const delta = last - prev;
    if (delta > 0.001) return { icon: '↗️', label: 'Improving', color: 'var(--accent)' };
    if (delta < -0.001) return { icon: '↘️', label: 'Declining', color: 'var(--error)' };
    return { icon: '➡️', label: 'Plateau', color: 'var(--warning)' };
}

function dupRateColor(dup, total) {
    if (!total || total === 0) return 'var(--text-muted)';
    const rate = dup / total;
    if (rate === 0) return 'var(--success, #10b981)';
    if (rate < 0.1) return 'var(--warning)';
    return 'var(--error)';
}

function fmtDuration(a, b) {
    return duration(a, b);
}

export {
    ACTIVE_STATUSES,
    QUEUED_STATUSES,
    FINISHED_STATUSES,
    FAILED_STATUSES,
    normalizeStatus,
    fmtDate,
    parseDate,
    duration,
    staleLimitMinutes,
    isStaleRun,
    runIssue,
    shortText,
    matchesFilter,
    matchesSearch,
    convergenceIndicator,
    dupRateColor,
    fmtDuration,
    totalFromIterations,
};

/**
 * Compute total for a field across iterations, handling cumulative vs per-iteration values.
 * X-series miners log cumulative n_scored (1527, 2561, 3713...) — summing would inflate.
 * Detect monotonically non-decreasing series and use max instead of sum.
 */
function totalFromIterations(iters, field = 'mol_generated') {
    const vals = iters.map(it => it[field] || 0);
    const sum = vals.reduce((a, b) => a + b, 0);
    if (vals.length < 2) return sum;
    const isCumulative = vals.every((v, i) => i === 0 || v >= vals[i - 1]);
    return isCumulative ? Math.max(...vals) : sum;
}
