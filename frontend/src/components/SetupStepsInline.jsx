import { useCallback, useEffect, useRef, useState } from 'react';

const STEP_ICONS = {
    pending: '\u23F3',
    running: '\uD83D\uDD04',
    passed: '\u2705',
    failed: '\u274C',
    done: '\u2705',
    error: '\u274C',
};

function normalizeStatus(status) {
    if (status === 'done') return 'passed';
    if (status === 'error') return 'failed';
    return status || 'pending';
}

function formatDuration(ms) {
    if (ms == null) return null;
    if (ms < 1000) return `${ms}ms`;
    return `${(ms / 1000).toFixed(1)}s`;
}

function formatElapsed(seconds) {
    const m = Math.floor(seconds / 60).toString().padStart(2, '0');
    const s = (seconds % 60).toString().padStart(2, '0');
    return `${m}:${s}`;
}

/**
 * Flatten steps for rendering.
 * - Steps without sub_steps render as normal rows.
 * - Steps with sub_steps render as a macro header (_isMacro=true)
 *   followed by each sub-step (_isSub=true).
 * Each item gets a unique _flatIndex for expand/collapse tracking.
 */
function flattenSteps(steps) {
    const flat = [];
    let idx = 0;
    for (const step of steps) {
        if (step.sub_steps?.length > 0) {
            flat.push({ ...step, _isMacro: true, _isSub: false, _flatIndex: idx++ });
            for (const sub of step.sub_steps) {
                flat.push({ ...sub, _isMacro: false, _isSub: true, _flatIndex: idx++ });
            }
        } else {
            flat.push({ ...step, _isMacro: false, _isSub: false, _flatIndex: idx++ });
        }
    }
    return flat;
}

/**
 * Count progress: sub-steps count individually; macro parents don't count.
 * Normal steps (no sub_steps) count as 1.
 */
function countProgress(steps) {
    let total = 0;
    let completed = 0;
    for (const step of steps) {
        if (step.sub_steps?.length > 0) {
            for (const sub of step.sub_steps) {
                total++;
                const s = normalizeStatus(sub.status);
                if (s === 'passed' || s === 'failed') completed++;
            }
        } else {
            total++;
            const s = normalizeStatus(step.status);
            if (s === 'passed' || s === 'failed') completed++;
        }
    }
    return { total, completed };
}

function StepRowInline({ item, isExpanded, onToggle }) {
    const status = normalizeStatus(item.status);
    const hasLogs = item.stdout || item.stderr;
    const isDone = status === 'passed' || status === 'failed';
    const hasWarnings = item.warnings?.length > 0;
    const icon = STEP_ICONS[item.status] || STEP_ICONS[status] || '\u23F3';

    const statusClass = `setup-step--${status}`;
    const typeClass = item._isMacro ? 'setup-macro-step' : item._isSub ? 'setup-sub-step' : '';

    const clickable = isDone && hasLogs && !item._isMacro;

    return (
        <>
            <div
                className={`setup-step ${statusClass} ${typeClass}`.trim()}
                onClick={() => clickable && onToggle(item._flatIndex)}
                style={{ cursor: clickable ? 'pointer' : 'default' }}
            >
                {clickable && (
                    <span className="setup-step-expand">{isExpanded ? '\u25BE' : '\u25B8'}</span>
                )}
                <span className="setup-step-icon">{icon}</span>
                <span className="setup-step-label">{item.label || item.name}</span>
                {hasWarnings && (
                    <span className="setup-step-warning-badge" title={item.warnings.join('\n')}>
                        \u26A0\uFE0F {item.warnings.length}
                    </span>
                )}
                {item.detail && isDone && (
                    <span className="setup-step-detail" title={item.detail}>{item.detail}</span>
                )}
                {item.duration_ms != null && isDone && (
                    <span className="setup-step-duration">{formatDuration(item.duration_ms)}</span>
                )}
            </div>

            {isExpanded && hasLogs && (
                <div className="setup-log-panel">
                    {item.stdout && <pre className="setup-log-stdout">{item.stdout}</pre>}
                    {item.stderr && <pre className="setup-log-stderr">{item.stderr}</pre>}
                </div>
            )}
        </>
    );
}

export default function SetupStepsInline({ steps = [], done = null, error = null, startedAt = null, isLive = false }) {
    const [expandedStep, setExpandedStep] = useState(null);
    const [elapsed, setElapsed] = useState(0);
    const timerRef = useRef(null);

    const toggleStep = useCallback((flatIndex) => {
        setExpandedStep((prev) => (prev === flatIndex ? null : flatIndex));
    }, []);

    // Elapsed timer
    useEffect(() => {
        if (!isLive || !startedAt) {
            setElapsed(0);
            return;
        }

        const start = new Date(startedAt).getTime();
        const tick = () => setElapsed(Math.floor((Date.now() - start) / 1000));
        tick(); // immediate first tick
        timerRef.current = setInterval(tick, 1000);

        return () => clearInterval(timerRef.current);
    }, [isLive, startedAt]);

    // Empty state
    if (steps.length === 0 && !error) {
        return (
            <div className="setup-inline-panel" style={{ textAlign: 'center', padding: '1.5rem' }}>
                <span style={{ opacity: 0.6 }}>Setup not run yet</span>
            </div>
        );
    }

    const flatItems = flattenSteps(steps);
    const { total, completed } = countProgress(steps);
    const progress = total > 0 ? (completed / total) * 100 : 0;

    const passedCount = flatItems.filter((it) => !it._isMacro && normalizeStatus(it.status) === 'passed').length;
    const failedCount = flatItems.filter((it) => !it._isMacro && normalizeStatus(it.status) === 'failed').length;

    // Collect all warnings from steps and sub-steps
    const allWarnings = [];
    for (const step of steps) {
        if (step.warnings?.length > 0) allWarnings.push(...step.warnings);
        if (step.sub_steps) {
            for (const sub of step.sub_steps) {
                if (sub.warnings?.length > 0) allWarnings.push(...sub.warnings);
            }
        }
    }

    const isRunning = isLive && !done && !error;
    const allPassed = done?.status === 'ready';

    return (
        <div className="setup-inline-panel">
            {/* Steps list */}
            <div className="setup-monitor-steps">
                {flatItems.map((item) => (
                    <StepRowInline
                        key={item._flatIndex}
                        item={item}
                        isExpanded={expandedStep === item._flatIndex}
                        onToggle={toggleStep}
                    />
                ))}
            </div>

            {/* Progress bar */}
            <div className="setup-progress-track">
                <div
                    className={`setup-progress-bar ${failedCount > 0 ? 'setup-progress-bar--error' : ''}`}
                    style={{ transform: `scaleX(${progress / 100})` }}
                />
            </div>

            {/* Warnings banner */}
            {allWarnings.length > 0 && (
                <div className="setup-monitor-warnings">
                    <strong>{'\u26A0\uFE0F'} {allWarnings.length} warning{allWarnings.length > 1 ? 's' : ''}</strong>
                    <ul>
                        {allWarnings.map((w, i) => (
                            <li key={i}>{w}</li>
                        ))}
                    </ul>
                </div>
            )}

            {/* Error */}
            {error && (
                <div className="setup-monitor-result setup-monitor-result--error">
                    {'\u274C'} {error}
                </div>
            )}

            {/* Done result */}
            {done && (
                <div className={`setup-monitor-result setup-monitor-result--${allPassed ? 'success' : 'error'}`}>
                    {allPassed
                        ? '\u2705 Setup complete \u2014 instance is ready!'
                        : `\u274C Setup failed \u2014 ${done.errors?.join(', ') || 'unknown error'}`}
                </div>
            )}

            {/* Footer summary */}
            <div className="setup-monitor-footer">
                {isRunning ? (
                    <>
                        <div className="setup-monitor-spinner" />
                        <span>
                            Setting up instance\u2026 ({completed}/{total})
                            {startedAt && ` \u2014 ${formatElapsed(elapsed)}`}
                        </span>
                    </>
                ) : (
                    <span className="setup-monitor-summary">
                        {passedCount}/{total} passed
                        {allWarnings.length > 0 && ` \u00B7 ${allWarnings.length} warning${allWarnings.length > 1 ? 's' : ''}`}
                        {failedCount > 0 && ` \u00B7 ${failedCount} failed`}
                        {done?.total_duration_ms != null && ` \u00B7 ${formatDuration(done.total_duration_ms)} total`}
                    </span>
                )}
            </div>
        </div>
    );
}
