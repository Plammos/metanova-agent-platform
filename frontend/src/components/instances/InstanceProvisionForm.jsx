import { useState, useEffect, useRef } from 'react';
import { api } from '../../api/client';
import MinerVersionPicker from './MinerVersionPicker';

export default function InstanceProvisionForm({
    provisionName, setProvisionName,
    timeLimitHours, setTimeLimitHours,
    actionLoading, onSubmit,
}) {
    const [provider, setProvider] = useState('tensordock');
    const [autoSetup, setAutoSetup] = useState(false);
    const [codeSource, setCodeSource] = useState('miner_version');
    const [minerVersionId, setMinerVersionId] = useState('');
    const [epochNumber, setEpochNumber] = useState('');
    const [timeoutSeconds, setTimeoutSeconds] = useState('900');

    const [miners, setMiners] = useState([]);
    const epochFetchedRef = useRef(false);

    useEffect(() => {
        if (!autoSetup) return;
        api.miners.list().then((data) => {
            const list = data?.versions || data || [];
            setMiners(Array.isArray(list) ? list : []);
        }).catch(() => {});
        if (!epochFetchedRef.current) {
            epochFetchedRef.current = true;
            api.epochs.list(0, 1).then((data) => {
                const epochs = data?.epochs || data || [];
                if (Array.isArray(epochs) && epochs.length > 0) {
                    setEpochNumber(String(epochs[0].epoch_number));
                }
            }).catch(() => {});
        }
    }, [autoSetup]);

    useEffect(() => {
        if (miners.length > 0 && !minerVersionId) {
            setMinerVersionId(String(miners[0].id));
        }
    }, [miners, minerVersionId]);

    // Auto-fill instance name from selected miner
    useEffect(() => {
        if (codeSource === 'miner_version' && minerVersionId && miners.length) {
            const miner = miners.find(m => String(m.id) === minerVersionId);
            if (miner) {
                const name = miner.name || miner.version_name || `v${miner.id}`;
                setProvisionName(name.toLowerCase().replace(/[^a-z0-9-]/g, '-'));
            }
        }
    }, [minerVersionId, miners, codeSource, setProvisionName]);

    const handleSubmit = (e) => {
        e.preventDefault();
        const payload = { name: provisionName || undefined, provider };
        if (timeLimitHours) payload.time_limit_hours = parseFloat(timeLimitHours);
        if (autoSetup) {
            payload.auto_setup = true;
            payload.auto_benchmark = true;
            payload.benchmark_code_source = codeSource;
            payload.benchmark_timeout_seconds = parseInt(timeoutSeconds);
            if (codeSource === 'miner_version' && minerVersionId) {
                payload.benchmark_miner_version_id = parseInt(minerVersionId);
            }
            if (epochNumber) {
                payload.benchmark_epoch_number = parseInt(epochNumber);
            }
        }
        onSubmit(e, payload);
    };

    const specItems = [
        { label: 'GPU', value: 'RTX 4090', accent: true },
        { label: 'GPUs', value: '1x' },
        { label: 'VRAM', value: '24 GB' },
        { label: 'OS', value: 'Ubuntu 24.04' },
        { label: 'SSH', value: provider === 'tensordock' ? 'user' : 'shadeform' },
    ];

    return (
        <div className="card" style={{ marginBottom: 'var(--space-4)', borderLeft: '3px solid var(--accent)', position: 'relative', zIndex: 10 }}>
            <form onSubmit={handleSubmit}>
                {/* ── Header + Spec Banner ── */}
                <div style={{ marginBottom: 'var(--space-4)' }}>
                    <div style={{
                        fontWeight: 600,
                        color: 'var(--accent)',
                        fontSize: 'var(--text-base)',
                        marginBottom: 'var(--space-2)',
                    }}>
                        Provision New GPU Instance
                    </div>
                    <div style={{
                        display: 'flex',
                        gap: 'var(--space-4)',
                        fontSize: 'var(--text-xs)',
                        color: 'var(--text-tertiary)',
                        flexWrap: 'wrap',
                    }}>
                        {specItems.map((s) => (
                            <span key={s.label} className="mono">
                                <span style={{ marginRight: '4px' }}>{s.label}</span>
                                <span style={{
                                    color: s.accent ? 'var(--accent)' : 'var(--text-secondary)',
                                    fontWeight: 600,
                                }}>{s.value}</span>
                            </span>
                        ))}
                    </div>
                </div>

                {/* ── Row 1: Provider, Name, Time Limit, Auto Setup ── */}
                <div style={{
                    display: 'grid',
                    gridTemplateColumns: 'auto minmax(160px, 1fr) auto auto',
                    gap: 'var(--space-3)',
                    alignItems: 'end',
                }}>
                    <div className="form-group">
                        <label className="form-label">Provider</label>
                        <div style={{ display: 'flex', gap: '4px' }}>
                            {[
                                { value: 'shadeform', label: 'Shadeform' },
                                { value: 'tensordock', label: 'TensorDock' },
                            ].map(opt => (
                                <button
                                    key={opt.value}
                                    type="button"
                                    className={`pill-toggle ${provider === opt.value ? 'active' : ''}`}
                                    onClick={() => setProvider(opt.value)}
                                >
                                    {opt.label}
                                </button>
                            ))}
                        </div>
                    </div>

                    <div className="form-group">
                        <label className="form-label">Instance Name (optional)</label>
                        <input
                            className="form-input"
                            type="text"
                            value={provisionName}
                            onChange={(e) => setProvisionName(e.target.value)}
                            placeholder="nova-benchmark"
                        />
                    </div>

                    <div className="form-group">
                        <label className="form-label">Time Limit (hrs)</label>
                        <input
                            className="form-input"
                            type="number"
                            step="0.5"
                            min="0.5"
                            value={timeLimitHours}
                            onChange={(e) => setTimeLimitHours(e.target.value)}
                            placeholder="e.g. 2"
                            style={{ width: '100px' }}
                            title="Auto-terminate after this many hours"
                        />
                    </div>

                    <label className="form-checkbox" style={{ paddingBottom: '6px', whiteSpace: 'nowrap' }}>
                        <input
                            type="checkbox"
                            checked={autoSetup}
                            onChange={(e) => setAutoSetup(e.target.checked)}
                        />
                        Auto Setup
                    </label>
                </div>

                {/* ── Row 2: Auto-Setup Pipeline (conditional) ── */}
                {autoSetup && (
                    <>
                        <hr style={{
                            border: 'none',
                            borderTop: '1px solid var(--border)',
                            margin: 'var(--space-4) 0',
                            opacity: 0.5,
                        }} />

                        <div className="form-grid-4" style={{
                                alignItems: 'end',
                            }}>
                                <div className="form-group">
                                    <label className="form-label">Code Source</label>
                                    <select
                                        className="form-input"
                                        value={codeSource}
                                        onChange={(e) => setCodeSource(e.target.value)}
                                    >
                                        <option value="miner_version">Miner Version</option>
                                    </select>
                                </div>

                                {codeSource === 'miner_version' && (
                                    <div className="form-group">
                                        <label className="form-label">Miner Version</label>
                                        {miners.length === 0
                                            ? <div className="form-input" style={{ color: 'var(--text-muted)' }}>Loading...</div>
                                            : <MinerVersionPicker
                                                miners={miners}
                                                value={minerVersionId}
                                                onChange={setMinerVersionId}
                                            />
                                        }
                                    </div>
                                )}

                                <div className="form-group">
                                    <label className="form-label">Epoch</label>
                                    <input
                                        className="form-input"
                                        type="number"
                                        min="1"
                                        value={epochNumber}
                                        onChange={(e) => setEpochNumber(e.target.value)}
                                        placeholder="Epoch #"
                                        style={{ width: '100px' }}
                                    />
                                </div>

                                <div className="form-group">
                                    <label className="form-label">Timeout</label>
                                    <select
                                        className="form-input"
                                        value={timeoutSeconds}
                                        onChange={(e) => setTimeoutSeconds(e.target.value)}
                                    >
                                        <option value="300">5 min</option>
                                        <option value="900">15 min</option>
                                        <option value="1800">30 min</option>
                                    </select>
                                </div>
                        </div>
                    </>
                )}

                {/* ── Submit ── */}
                <div style={{
                    display: 'flex',
                    justifyContent: 'flex-end',
                    marginTop: 'var(--space-4)',
                    paddingTop: 'var(--space-3)',
                    borderTop: '1px solid color-mix(in srgb, var(--border) 50%, transparent)',
                }}>
                    <button type="submit" className="btn btn-primary" disabled={actionLoading === 'provision'}>
                        {actionLoading === 'provision' ? 'Provisioning...' : autoSetup ? 'Launch RTX 4090 (Auto)' : 'Launch RTX 4090'}
                    </button>
                </div>
            </form>
        </div>
    );
}
