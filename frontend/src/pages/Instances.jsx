import React, { useState, useEffect, useCallback } from 'react';
import { useApi } from '../hooks/useApi';
import { api } from '../api/client';
import { PageHeader, StatCard, StatusBadge, LoadingBar, EmptyState, ErrorBanner } from '../components/Shared';
import { useToast } from '../components/Toast';
import SetupStepsInline from '../components/SetupStepsInline';
import InstanceProvisionForm from '../components/instances/InstanceProvisionForm';
import InstanceCostPanel from '../components/instances/InstanceCostPanel';
import { XCircle, CheckCircle, Settings, Clock, Rocket, RefreshCw, Radio, Monitor, Circle } from 'lucide-react';

const COL_COUNT = 11;

function formatExpiresIn(expiresAtIso) {
    if (!expiresAtIso) return '—';
    const diff = new Date(expiresAtIso) - new Date();
    if (diff <= 0) return 'Expired';
    const h = Math.floor(diff / 3600000);
    const m = Math.floor((diff % 3600000) / 60000);
    return `${h}h ${m}m`;
}

function formatRuntime(hours) {
    if (!hours || hours <= 0) return '—';
    const h = Math.floor(hours);
    const m = Math.round((hours - h) * 60);
    if (h === 0) return `${m}m`;
    return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

function formatCost(value) {
    if (value == null) return '—';
    return `$${value.toFixed(2)}`;
}

function formatCheckLabel(name) {
    return name.replace(/_/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase());
}

function AutoSetupProgress({ progress }) {
    if (!progress) return null;
    const { current_step, current_step_index, total_steps, steps, error, started_at } = progress;

    // Elapsed time
    const elapsed = started_at ? Math.floor((Date.now() - new Date(started_at).getTime()) / 1000) : 0;
    const mins = Math.floor(elapsed / 60);
    const secs = elapsed % 60;
    const elapsedStr = mins > 0 ? `${mins}m ${secs}s` : `${secs}s`;

    if (error) {
        const failedStep = steps?.find(s => s.status === 'error');
        return (
            <span className="badge danger" title={error} style={{ fontSize: 'var(--text-xs)' }}>
                {failedStep ? <><XCircle size={12} /> {failedStep.label}</> : <><XCircle size={12} /> Falhou</>}
            </span>
        );
    }

    const currentStep = steps?.find(s => s.status === 'running');
    const label = currentStep?.label || current_step || 'Setup';
    const stepNum = (current_step_index ?? 0) + 1;

    return (
        <span
            className="badge warning"
            style={{ fontSize: 'var(--text-xs)', animation: 'pulse 2s ease-in-out infinite' }}
            title={steps?.map(s => `${s.status === 'done' ? '[done]' : s.status === 'running' ? '[running]' : '[pending]'} ${s.label}`).join('\n')}
        >
            <Settings size={12} /> {label} ({stepNum}/{total_steps}) — {elapsedStr}
        </span>
    );
}

export default function InstancesPage() {
    const toast = useToast();
    const { data, loading, error, refetch } = useApi(() => api.instances.list());
    const [provisionName, setProvisionName] = useState('');
    const [timeLimitHours, setTimeLimitHours] = useState('0.5');
    const [showProvision, setShowProvision] = useState(false);
    const [actionLoading, setActionLoading] = useState(null);
    const [statusResult, setStatusResult] = useState(null);
    const [expandedInstanceId, setExpandedInstanceId] = useState(null);

    // Cost tracking state
    const [costData, setCostData] = useState(null);
    const [showCostReport, setShowCostReport] = useState(false);

    // Credit balance editing
    const [editingBalance, setEditingBalance] = useState(false);
    const [balanceInput, setBalanceInput] = useState('');

    const fetchCosts = useCallback(() => {
        api.instances.costs().then(setCostData).catch(() => { });
    }, []);

    useEffect(() => { fetchCosts(); }, [data, fetchCosts]);

    // Auto-refresh costs every 60s for live active instance tracking
    useEffect(() => {
        const interval = setInterval(fetchCosts, 60_000);
        return () => clearInterval(interval);
    }, [fetchCosts]);

    // Auto-poll status for PROVISIONING instances every 10s
    useEffect(() => {
        const provisioning = data?.instances?.filter(
            (i) => i.status?.toLowerCase() === 'provisioning'
        ) ?? [];
        if (provisioning.length === 0) return;

        const interval = setInterval(async () => {
            for (const inst of provisioning) {
                try {
                    const result = await api.instances.status(inst.id);
                    if (result.status !== 'provisioning') {
                        refetch();
                        break;
                    }
                } catch { /* ignore polling errors */ }
            }
        }, 10_000);
        return () => clearInterval(interval);
    }, [data, refetch]);

    // Auto-poll for instances with setup in progress (every 10s)
    useEffect(() => {
        const hasSetupInProgress = data?.instances?.some(
            i => i.status?.toLowerCase() === 'setting_up' && !i.setup_completed_at
        );
        if (!hasSetupInProgress) return;
        const interval = setInterval(refetch, 10_000);
        return () => clearInterval(interval);
    }, [data, refetch]);

    // Auto-expand row when an instance transitions to SETTING_UP
    useEffect(() => {
        if (expandedInstanceId != null) return;
        const settingUp = data?.instances?.find(
            i => i.status?.toLowerCase() === 'setting_up' && !i.setup_completed_at
        );
        if (settingUp) {
            setExpandedInstanceId(settingUp.id);
        }
    }, [data, expandedInstanceId]);

    const handleSetBalance = async () => {
        const value = parseFloat(balanceInput);
        if (isNaN(value) || value < 0) {
            toast.error('Enter a valid positive number');
            return;
        }
        try {
            await api.instances.setBalance(value);
            toast.success(`Credit balance set to $${value.toFixed(2)}`);
            setEditingBalance(false);
            setBalanceInput('');
            fetchCosts();
        } catch (err) {
            toast.error(`Failed to set balance: ${err.message}`);
        }
    };

    const handleSync = async () => {
        try {
            setActionLoading('sync');
            const result = await api.instances.sync();
            toast.success(`Sync complete — Updated: ${result.updated}, Deleted: ${result.deleted}, Remote: ${result.remote_count}`);
            refetch();
        } catch (err) {
            toast.error(`Sync failed: ${err.message}`);
        } finally {
            setActionLoading(null);
        }
    };


    const handleProvision = async (e, payload) => {
        e.preventDefault();
        try {
            setActionLoading('provision');
            await api.instances.provision(payload);
            setProvisionName('');
            setTimeLimitHours('');
            setShowProvision(false);
            const isTD = payload?.provider === 'tensordock';
            const msg = isTD
                ? 'TensorDock instance queued — provisioning in background'
                : payload?.auto_setup
                    ? 'Instance provisioned with auto-setup enabled'
                    : 'Instance provisioned successfully';
            toast.success(msg);
            refetch();
        } catch (err) {
            toast.error(`Provision failed: ${err.message}`);
        } finally {
            setActionLoading(null);
        }
    };

    const handleDelete = async (id) => {
        if (!confirm(`Delete instance #${id}? This will also terminate it on the cloud provider.`)) return;
        try {
            setActionLoading(`del-${id}`);
            const result = await api.instances.delete(id);
            if (result.remote_deleted === true) {
                toast.success(`Instance #${id} deleted locally AND remotely.`);
            } else if (result.remote_deleted === false) {
                toast.warn(`Instance #${id} deleted locally, but remote delete failed: ${result.remote_error}`);
            } else {
                toast.success(`Instance #${id} deleted locally (no remote instance).`);
            }
            refetch();
        } catch (err) {
            toast.error(`Delete failed: ${err.message}`);
        } finally {
            setActionLoading(null);
        }
    };

    const handleCheckStatus = async (id) => {
        try {
            setActionLoading(`status-${id}`);
            const result = await api.instances.status(id);
            setStatusResult({ id, ...result });
            refetch();
        } catch (err) {
            toast.error(`Status check failed: ${err.message}`);
        } finally {
            setActionLoading(null);
        }
    };

    const handleSetup = async (id) => {
        try {
            setActionLoading(`setup-${id}`);
            await api.instances.setup(id);
            setExpandedInstanceId(id);
            refetch();
        } catch (err) {
            toast.error(`Setup trigger failed: ${err.message}`);
        } finally {
            setActionLoading(null);
        }
    };

    const handleExtend = async (id, hours = 1) => {
        try {
            setActionLoading(`extend-${id}`);
            const result = await api.instances.extend(id, hours);
            const newExpiry = result.expires_at ? new Date(result.expires_at).toLocaleTimeString() : '—';
            toast.success(`Instance #${id} extended by ${hours}h — expires at ${newExpiry}`);
            refetch();
        } catch (err) {
            toast.error(`Extend failed: ${err.message}`);
        } finally {
            setActionLoading(null);
        }
    };

    const displayProvider = (p) => p === 'excesssupply' ? 'Shadeform' : p === 'tensordock' ? 'TensorDock' : p ? p.charAt(0).toUpperCase() + p.slice(1) : '—';
    const activeCount = data?.instances?.filter((i) => ['active', 'ready'].includes(i.status?.toLowerCase())).length ?? 0;
    const providers = [...new Set(data?.instances?.map((i) => displayProvider(i.provider)) ?? [])];

    // Build a cost lookup from costData for inline table display
    const costMap = {};
    if (costData?.instances) {
        for (const c of costData.instances) {
            costMap[c.id] = c;
        }
    }

    function getStepsForInstance(inst) {
        if (inst.auto_setup_progress) {
            return inst.auto_setup_progress.steps || [];
        }
        if (inst.setup_result?.checks) {
            return inst.setup_result.checks.map(c => ({
                name: c.name,
                label: formatCheckLabel(c.name),
                status: c.passed ? 'passed' : 'failed',
                detail: c.detail || '',
                stdout: c.stdout || '',
                stderr: c.stderr || '',
                duration_ms: c.duration_ms,
                warnings: c.warnings || null,
            }));
        }
        return [];
    }

    function getDoneForInstance(inst) {
        if (inst.auto_setup_progress) return null;
        if (inst.setup_result) {
            return {
                status: inst.setup_result.status,
                errors: inst.setup_result.errors,
                warnings: inst.setup_result.warnings,
                total_duration_ms: inst.setup_result.total_duration_ms,
            };
        }
        return null;
    }

    function getErrorForInstance(inst) {
        return inst.auto_setup_progress?.error || null;
    }

    return (
        <>
            <PageHeader title="Instances" subtitle="GPU instance lifecycle — provision, setup, delete">
                <button className="btn btn-primary" onClick={() => setShowProvision(!showProvision)}>
                    {showProvision ? '✕ Cancel' : <><Rocket size={14} /> Provision GPU</>}
                </button>
                <div style={{ width: 1, height: 24, background: 'var(--border)', margin: '0 var(--space-2)' }}></div>
                <button
                    className="btn"
                    onClick={handleSync}
                    disabled={actionLoading === 'sync'}
                    title="Sync with Shadeform API"
                >
                    {actionLoading === 'sync' ? <><RefreshCw size={14} className="spinning" />...</> : <><RefreshCw size={14} /> Sync</>}
                </button>
            </PageHeader>

            <ErrorBanner errors={[error && 'Instance Data']} onRetry={refetch} />

            {loading && <LoadingBar />}

            {/* Provision Form */}
            {showProvision && (
                <InstanceProvisionForm
                    provisionName={provisionName}
                    setProvisionName={setProvisionName}
                    timeLimitHours={timeLimitHours}
                    setTimeLimitHours={setTimeLimitHours}
                    actionLoading={actionLoading}
                    onSubmit={handleProvision}
                />
            )}

            {/* Status Result Toast */}
            {statusResult && (
                <div className="card" style={{ marginBottom: 'var(--space-4)', borderLeft: '3px solid var(--accent)' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <div>
                            <strong style={{ color: 'var(--accent)' }}>Status Check — Instance #{statusResult.id}</strong>
                            <div className="mono" style={{ fontSize: 'var(--text-sm)', marginTop: 'var(--space-1)' }}>
                                Status: <StatusBadge status={statusResult.status} />
                                {statusResult.shade_status && <> | Shade: {statusResult.shade_status}</>}
                                {statusResult.ip && <> | IP: {statusResult.ip}</>}
                                {statusResult.error && <span style={{ color: 'var(--danger)' }}> | Error: {statusResult.error}</span>}
                            </div>
                            {statusResult.shade_details && (
                                <div style={{ color: 'var(--danger)', fontSize: 'var(--text-xs)', marginTop: 'var(--space-1)' }}>
                                    Provider: {statusResult.shade_details}
                                </div>
                            )}
                        </div>
                        <button className="btn" style={{ padding: '2px 8px' }} onClick={() => setStatusResult(null)}>✕</button>
                    </div>
                </div>
            )}

            <div className="stat-grid">
                <StatCard label="Total Instances" value={data?.count ?? 0} variant="accent" />
                <StatCard label="Active / Ready" value={activeCount} variant="info" />
                <StatCard label="Providers" value={providers.length > 0 ? providers.join(', ') : '—'} />
                <StatCard
                    label="Total Spent"
                    value={costData ? formatCost(costData.balance_available ? costData.spending_since_set : costData.total_cost) : '—'}
                    variant="warning"
                />
            </div>

            <InstanceCostPanel
                costData={costData}
                showCostReport={showCostReport}
                setShowCostReport={setShowCostReport}
                editingBalance={editingBalance}
                setEditingBalance={setEditingBalance}
                balanceInput={balanceInput}
                setBalanceInput={setBalanceInput}
                onSetBalance={handleSetBalance}
            />

            {data?.instances?.length > 0 ? (
                <div className="card">
                    <div className="table-container">
                        <table>
                            <thead>
                                <tr>
                                    <th>ID</th>
                                    <th>Name</th>
                                    <th>IP</th>
                                    <th>GPU</th>
                                    <th>Provider</th>
                                    <th>Status</th>
                                    <th>Runtime</th>
                                    <th>Expires In</th>
                                    <th>Cost</th>
                                    <th>Setup</th>
                                    <th>Actions</th>
                                </tr>
                            </thead>
                            <tbody>
                                {data.instances.map((inst) => {
                                    const ic = costMap[inst.id];
                                    const isExpanded = expandedInstanceId === inst.id;
                                    return (
                                        <React.Fragment key={inst.id}>
                                            <tr
                                                className="instance-row-expandable"
                                                onClick={() => setExpandedInstanceId(isExpanded ? null : inst.id)}
                                                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setExpandedInstanceId(isExpanded ? null : inst.id); } }}
                                                tabIndex={0}
                                                role="button"
                                                style={{ cursor: 'pointer' }}
                                            >
                                                <td className="mono">
                                                    <span className={`instance-row-chevron${isExpanded ? ' instance-row-chevron--open' : ''}`}>&#9656;</span>
                                                    #{inst.id}
                                                </td>
                                                <td>{inst.name || '—'}</td>
                                                <td className="mono">{inst.ip || '—'}</td>
                                                <td className="mono" style={{ whiteSpace: 'nowrap' }}>{(inst.gpu_type || '—').replace(/.*?(RTX)\s*(\d+)/i, '$1$2')}</td>
                                                <td>
                                                    <span className={`badge ${inst.provider === 'manual' ? 'neutral' : 'accent'}`}>
                                                        {displayProvider(inst.provider)}
                                                    </span>
                                                </td>
                                                <td style={{ whiteSpace: 'nowrap' }}>
                                                    <StatusBadge status={inst.status} />
                                                    {inst.auto_setup && (
                                                        <span className="badge accent" style={{ marginLeft: '4px', fontSize: '10px', padding: '1px 5px', verticalAlign: 'middle' }} title={inst.auto_config?.auto_benchmark ? 'Auto setup + benchmark' : 'Auto setup enabled'}>
                                                            AUTO
                                                        </span>
                                                    )}
                                                    {inst.error_message && (
                                                        <div
                                                            title={inst.error_message}
                                                            style={{
                                                                color: 'var(--danger)',
                                                                fontSize: 'var(--text-xs)',
                                                                marginTop: '2px',
                                                                maxWidth: '180px',
                                                                overflow: 'hidden',
                                                                textOverflow: 'ellipsis',
                                                                whiteSpace: 'nowrap',
                                                            }}
                                                        >
                                                            {inst.error_message}
                                                        </div>
                                                    )}
                                                </td>
                                                <td className="mono" style={{ fontSize: 'var(--text-sm)' }}>
                                                    {ic ? formatRuntime(ic.runtime_hours) : '—'}
                                                </td>
                                                <td className="mono" style={{
                                                    fontSize: 'var(--text-sm)',
                                                    color: inst.expires_at ? 'var(--accent)' : 'var(--text-tertiary)',
                                                }}>
                                                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                                                        {formatExpiresIn(inst.expires_at)}
                                                        {!['deleted', 'expired', 'error'].includes(inst.status?.toLowerCase()) && (
                                                            <button
                                                                className="btn"
                                                                style={{ padding: '1px 5px', fontSize: '10px', lineHeight: 1, minWidth: 'auto' }}
                                                                onClick={(e) => { e.stopPropagation(); handleExtend(inst.id, 1); }}
                                                                disabled={actionLoading === `extend-${inst.id}`}
                                                                title="Extend by 1 hour"
                                                            >
                                                                {actionLoading === `extend-${inst.id}` ? '...' : '+1h'}
                                                            </button>
                                                        )}
                                                    </span>
                                                </td>
                                                <td className="mono" style={{
                                                    fontSize: 'var(--text-sm)',
                                                    color: ic?.is_active ? 'var(--accent-yellow, #f0a030)' : 'var(--text-primary)',
                                                    fontWeight: ic?.cost > 1 ? 600 : 400,
                                                }}>
                                                    {ic ? formatCost(ic.cost) : '—'}
                                                </td>
                                                <td style={{ whiteSpace: 'nowrap' }} onClick={(e) => e.stopPropagation()}>
                                                    {inst.setup_completed_at ? ((() => {
                                                        const setupOk = inst.setup_result?.status === 'ready';
                                                        const manualFix = !setupOk && inst.status?.toLowerCase() === 'ready';
                                                        const badgeClass = setupOk || manualFix ? 'info' : 'danger';
                                                        const label = setupOk ? 'Configured' : manualFix ? 'Fixed manually' : 'Failed';
                                                        const Icon = setupOk || manualFix ? CheckCircle : XCircle;
                                                        return (
                                                        <button
                                                            className={`badge ${badgeClass}`}
                                                            style={{ cursor: 'pointer', border: 'none', fontSize: 'var(--text-xs)' }}
                                                            onClick={() => setExpandedInstanceId(isExpanded ? null : inst.id)}
                                                            title="Click to view setup details"
                                                        >
                                                            <Icon size={12} /> {label}
                                                        </button>);
                                                    })()
                                                    ) : inst.auto_setup_progress ? (
                                                        <AutoSetupProgress progress={inst.auto_setup_progress} />
                                                    ) : inst.status?.toLowerCase() === 'setting_up' ? (
                                                        <span className="badge warning" style={{ fontSize: 'var(--text-xs)', animation: 'pulse 2s ease-in-out infinite' }}>
                                                            <Clock size={12} /> Setting up...
                                                        </span>
                                                    ) : (
                                                        <span className="badge neutral" style={{ opacity: 0.5 }}><Circle size={10} /> Not Run</span>
                                                    )}
                                                </td>
                                                <td>
                                                    <div style={{ display: 'flex', gap: '4px', alignItems: 'center', whiteSpace: 'nowrap' }} onClick={(e) => e.stopPropagation()}>
                                                        <button
                                                            className="btn"
                                                            style={{ padding: '2px 8px', fontSize: 'var(--text-xs)' }}
                                                            onClick={() => handleCheckStatus(inst.id)}
                                                            disabled={actionLoading === `status-${inst.id}`}
                                                        >
                                                            {actionLoading === `status-${inst.id}` ? '...' : <><Radio size={12} /> Status</>}
                                                        </button>
                                                        {['active', 'ready'].includes(inst.status?.toLowerCase()) && (
                                                            <button
                                                                className="btn"
                                                                style={{ padding: '2px 8px', fontSize: 'var(--text-xs)' }}
                                                                onClick={() => handleSetup(inst.id)}
                                                                disabled={actionLoading === `setup-${inst.id}`}
                                                            >
                                                                {actionLoading === `setup-${inst.id}` ? '...' : <><Settings size={12} /> Setup</>}
                                                            </button>
                                                        )}
                                                        <button
                                                            className="btn btn-danger"
                                                            style={{ padding: '2px 8px', fontSize: 'var(--text-xs)' }}
                                                            onClick={() => handleDelete(inst.id)}
                                                            disabled={actionLoading === `del-${inst.id}`}
                                                        >
                                                            Delete
                                                        </button>
                                                    </div>
                                                </td>
                                            </tr>
                                            {isExpanded && (
                                                <tr className="setup-expanded-row">
                                                    <td colSpan={COL_COUNT}>
                                                        <SetupStepsInline
                                                            steps={getStepsForInstance(inst)}
                                                            done={getDoneForInstance(inst)}
                                                            error={getErrorForInstance(inst)}
                                                            startedAt={inst.auto_setup_progress?.started_at}
                                                            isLive={!inst.setup_completed_at && inst.status?.toLowerCase() === 'setting_up'}
                                                        />
                                                    </td>
                                                </tr>
                                            )}
                                        </React.Fragment>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                </div>
            ) : !loading ? (
                <EmptyState icon={<Monitor size={28} />} text="No instances. Click 'Provision GPU' to launch a cloud GPU." />
            ) : null}
        </>
    );
}
