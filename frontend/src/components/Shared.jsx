import { memo } from 'react';
import { isStaleRun, runIssue } from '../utils/formatters';
import { AlertTriangle, RefreshCw, Inbox } from 'lucide-react';

export const StatusBadge = memo(function StatusBadge({ status, run }) {
    const map = {
        active: 'success', ready: 'success', completed: 'success',
        running: 'info', deploying: 'info', scoring: 'info', validating: 'info',
        pending: 'warning', preflight: 'warning', provisioning: 'warning', setting_up: 'warning',
        error: 'error', failed: 'error', expired: 'neutral', deleted: 'neutral',
        archived: 'neutral',
    };
    const variant = map[status?.toLowerCase()] || 'neutral';
    const stale = run && isStaleRun(run);
    const issue = run && runIssue(run);

    return (
        <span className={`badge ${stale ? 'error' : variant}`} title={issue || ''}>
            {status}
            {stale && <span className="stale-pulse" aria-label="Stuck"> <AlertTriangle size={10} /></span>}
        </span>
    );
});

export const StatCard = memo(function StatCard({ label, value, variant = '', change, className = '' }) {
    return (
        <div className={`stat-card ${className}`.trim()}>
            <div className="stat-label">{label}</div>
            <div className={`stat-value ${variant}`}>{value}</div>
            {change && <div className="stat-change">{change}</div>}
        </div>
    );
});

export function EmptyState({ icon, text = 'No data yet' }) {
    return (
        <div className="empty-state">
            <div className="empty-state-icon">
                {icon || <Inbox size={28} />}
            </div>
            <div className="empty-state-text">{text}</div>
        </div>
    );
}

export function LoadingBar() {
    return <div className="loading-bar" />;
}

export function PageHeader({ title, subtitle, children }) {
    return (
        <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
            <div>
                <h1 className="page-title">{title}</h1>
                {subtitle && <p className="page-subtitle">{subtitle}</p>}
            </div>
            {children && <div style={{ display: 'flex', gap: 'var(--space-3)', alignItems: 'center' }}>{children}</div>}
        </div>
    );
}

export function ErrorBanner({ errors, onRetry }) {
    const active = errors.filter(Boolean);
    if (!active.length) return null;
    return (
        <div className="error-banner">
            <AlertTriangle size={14} />
            <span style={{ flex: 1 }}>
                Failed to load: {active.join(', ')}
            </span>
            {onRetry && (
                <button className="btn" style={{ padding: '2px 10px', fontSize: 'var(--text-xs)' }} onClick={onRetry}>
                    Retry
                </button>
            )}
        </div>
    );
}

export function RefreshButton({ onClick }) {
    return (
        <button className="btn btn-icon" onClick={onClick}>
            <RefreshCw size={14} />
            <span>Refresh</span>
        </button>
    );
}
