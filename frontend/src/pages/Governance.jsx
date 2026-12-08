import { useState, useEffect } from 'react';
import { useApi } from '../hooks/useApi';
import { api, setApiKey, getApiKey } from '../api/client';
import { PageHeader, StatCard, LoadingBar, EmptyState, ErrorBanner, RefreshButton } from '../components/Shared';
import { KeyRound, Shield, Lock, Unlock, FileText } from 'lucide-react';

export default function GovernancePage() {
    const gates = useApi(() => api.governance.gates());
    const audit = useApi(() => api.governance.audit(0, 20));
    const [toggling, setToggling] = useState(null);
    const [keyInput, setKeyInput] = useState(getApiKey());
    const [keySaved, setKeySaved] = useState(!!getApiKey());

    useEffect(() => {
        setKeySaved(!!getApiKey());
    }, []);

    const handleSaveKey = () => {
        setApiKey(keyInput.trim());
        setKeySaved(!!keyInput.trim());
    };

    const handleClearKey = () => {
        setApiKey('');
        setKeyInput('');
        setKeySaved(false);
    };

    const handleToggle = async (name, currentValue) => {
        setToggling(name);
        try {
            await api.governance.toggleGate(name, !currentValue);
            gates.refetch();
        } catch (err) {
            alert(`Toggle failed: ${err.message}`);
        } finally {
            setToggling(null);
        }
    };

    const handleRefresh = () => {
        gates.refetch();
        audit.refetch();
    };

    const gateEntries = gates.data ? Object.entries(gates.data) : [];
    const openCount = gateEntries.filter(([, v]) => v).length;
    const blockedCount = gateEntries.filter(([, v]) => !v).length;

    return (
        <>
            <PageHeader title="Governance" subtitle="Veto gates, audit trail, and system controls">
                <RefreshButton onClick={handleRefresh} />
            </PageHeader>

            <ErrorBanner
                errors={[gates.error && 'Veto Gates', audit.error && 'Audit Trail']}
                onRetry={handleRefresh}
            />

            {/* API Key */}
            <div className="card" style={{ marginBottom: '1rem' }}>
                <div className="card-header">
                    <span className="card-title"><KeyRound size={14} style={{ marginRight: '6px' }} /> API Authentication</span>
                    <span className={`badge ${keySaved ? 'success' : 'neutral'}`}>
                        {keySaved ? <><Unlock size={12} /> Unlocked</> : <><Lock size={12} /> Locked</>}
                    </span>
                </div>
                <div style={{ padding: '1rem', display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                    <input
                        type="password"
                        value={keyInput}
                        onChange={(e) => setKeyInput(e.target.value)}
                        placeholder="Enter API key for protected operations..."
                        style={{
                            flex: 1,
                            padding: '0.5rem 0.75rem',
                            borderRadius: '6px',
                            border: '1px solid var(--border)',
                            background: 'var(--bg-secondary)',
                            color: 'var(--text-primary)',
                            fontFamily: 'monospace',
                            fontSize: '0.875rem',
                        }}
                        onKeyDown={(e) => e.key === 'Enter' && handleSaveKey()}
                    />
                    <button className="btn btn-primary" onClick={handleSaveKey} disabled={!keyInput.trim()}>
                        Save
                    </button>
                    {keySaved && (
                        <button className="btn btn-secondary" onClick={handleClearKey}>
                            Clear
                        </button>
                    )}
                </div>
            </div>

            {gates.loading && <LoadingBar />}

            <div className="stat-grid">
                <StatCard label="Total Gates" value={gateEntries.length} variant="accent" />
                <StatCard label="Open" value={openCount} variant="info" />
                <StatCard label="Blocked" value={blockedCount} variant={blockedCount > 0 ? 'error' : ''} />
            </div>

            {/* Veto Gates */}
            <div className="card">
                <div className="card-header">
                    <span className="card-title">Veto Gates</span>
                    <span className="badge info">{gateEntries.length}</span>
                </div>
                {gateEntries.length > 0 ? (
                    <div className="table-container">
                        <table>
                            <thead>
                                <tr>
                                    <th>Gate</th>
                                    <th>Status</th>
                                    <th>Action</th>
                                </tr>
                            </thead>
                            <tbody>
                                {gateEntries.map(([name, enabled]) => (
                                    <tr key={name}>
                                        <td className="mono">{name}</td>
                                        <td>
                                            <span className={`badge ${enabled ? 'success' : 'error'}`}>
                                                {enabled ? 'OPEN' : 'BLOCKED'}
                                            </span>
                                        </td>
                                        <td>
                                            <button
                                                className={`btn ${enabled ? 'btn-secondary' : 'btn-primary'}`}
                                                onClick={() => handleToggle(name, enabled)}
                                                disabled={toggling === name}
                                            >
                                                {toggling === name ? '...' : enabled ? 'Block' : 'Open'}
                                            </button>
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                ) : !gates.loading ? (
                    <EmptyState icon={<Shield size={28} />} text="No gates configured" />
                ) : null}
            </div>

            {/* Audit Trail */}
            <div className="card">
                <div className="card-header">
                    <span className="card-title">Audit Trail</span>
                    <span className="badge neutral">{audit.data?.count ?? 0}</span>
                </div>
                {audit.data?.entries?.length > 0 ? (
                    <div className="table-container">
                        <table>
                            <thead>
                                <tr>
                                    <th>Time</th>
                                    <th>Action</th>
                                    <th>Entity</th>
                                    <th>Trace</th>
                                </tr>
                            </thead>
                            <tbody>
                                {audit.data.entries.map((e) => (
                                    <tr key={e.id}>
                                        <td className="mono">{e.timestamp}</td>
                                        <td className="mono">{e.action}</td>
                                        <td className="mono">{e.entity_type}/{e.entity_id}</td>
                                        <td className="mono">{e.trace_id || '—'}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                ) : !audit.loading ? (
                    <EmptyState icon={<FileText size={28} />} text="No audit entries yet. Actions will be logged here." />
                ) : null}
            </div>
        </>
    );
}
