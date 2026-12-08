import { useState, useEffect, useMemo, Fragment } from 'react';
import { useApi } from '../hooks/useApi';
import { api } from '../api/client';
import { PageHeader, StatCard, LoadingBar, EmptyState, ErrorBanner } from '../components/Shared';
import { useToast } from '../components/Toast';
import { useFocusTrap } from '../hooks/useFocusTrap';
import { FileText, Check, Clipboard, Download, Target, Ban, FlaskConical, Pill, Scale, Atom, RefreshCw, Wrench, Trash2 } from 'lucide-react';

function ProteinBadges({ proteins, label, variant = 'accent' }) {
    if (!proteins?.length) return <span className="text-muted">—</span>;
    return (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px', alignItems: 'center' }}>
            <span className="text-muted" style={{ fontSize: 'var(--text-xs)', marginRight: '2px' }}>{label}:</span>
            {proteins.map((p) => (
                <a
                    key={p}
                    href={`https://www.uniprot.org/uniprot/${p}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={`badge ${variant}`}
                    style={{ fontSize: 'var(--text-xs)', cursor: 'pointer', textDecoration: 'none' }}
                    title={`View ${p} on UniProt`}
                >
                    {p}
                </a>
            ))}
        </div>
    );
}

function InputPanel({ data, onClose, epochNumber }) {
    const [copied, setCopied] = useState(false);
    const focusTrapRef = useFocusTrap(true);

    const jsonStr = JSON.stringify(data, null, 2);

    const handleCopy = () => {
        navigator.clipboard.writeText(jsonStr);
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
    };

    const handleDownload = () => {
        const blob = new Blob([jsonStr], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `input_epoch_${epochNumber}.json`;
        a.click();
        URL.revokeObjectURL(url);
    };

    const challenge = data?.challenge || {};
    const config = data?.config || {};

    return (
        <div className="input-panel-overlay" onClick={onClose} role="dialog" aria-modal="true" aria-label={`Input JSON for Epoch ${epochNumber}`}>
            <div className="input-panel" ref={focusTrapRef} onClick={(e) => e.stopPropagation()}>
                <div className="input-panel-header">
                    <h3><FileText size={16} style={{ verticalAlign: 'middle', marginRight: '6px' }} />input.json — Epoch {epochNumber}</h3>
                    <div style={{ display: 'flex', gap: '8px' }}>
                        <button className="btn btn-sm" onClick={handleCopy}>
                            {copied ? <><Check size={14} /> Copied!</> : <><Clipboard size={14} /> Copy</>}
                        </button>
                        <button className="btn btn-sm btn-primary" onClick={handleDownload}>
                            <Download size={14} /> Download
                        </button>
                        <button className="btn btn-sm" onClick={onClose}>✕</button>
                    </div>
                </div>

                <div className="input-panel-summary">
                    <div className="input-summary-grid">
                        <div className="input-summary-item">
                            <span className="input-summary-label"><Target size={14} style={{ verticalAlign: 'middle', marginRight: '4px' }} />Targets</span>
                            <span className="input-summary-value">{challenge.target_sequences?.length || 0} sequences</span>
                        </div>
                        <div className="input-summary-item">
                            <span className="input-summary-label"><Ban size={14} style={{ verticalAlign: 'middle', marginRight: '4px' }} />Antitargets</span>
                            <span className="input-summary-value">{challenge.antitarget_sequences?.length || 0} sequences</span>
                        </div>
                        <div className="input-summary-item">
                            <span className="input-summary-label"><FlaskConical size={14} style={{ verticalAlign: 'middle', marginRight: '4px' }} />Reaction</span>
                            <span className="input-summary-value mono">{challenge.allowed_reaction || '—'}</span>
                        </div>
                        <div className="input-summary-item">
                            <span className="input-summary-label"><Pill size={14} style={{ verticalAlign: 'middle', marginRight: '4px' }} />Molecules</span>
                            <span className="input-summary-value mono">{config.num_molecules || '—'}</span>
                        </div>
                        <div className="input-summary-item">
                            <span className="input-summary-label"><Scale size={14} style={{ verticalAlign: 'middle', marginRight: '4px' }} />AT Weight</span>
                            <span className="input-summary-value mono">{config.antitarget_weight || '—'}</span>
                        </div>
                        <div className="input-summary-item">
                            <span className="input-summary-label"><Atom size={14} style={{ verticalAlign: 'middle', marginRight: '4px' }} />Heavy Atoms</span>
                            <span className="input-summary-value mono">≥{config.min_heavy_atoms || '—'}</span>
                        </div>
                    </div>
                </div>

                <div className="input-panel-code">
                    <pre><code>{jsonStr}</code></pre>
                </div>
            </div>
        </div>
    );
}

function EpochDetailRow({ epoch }) {
    return (
        <tr className="detail-row">
            <td colSpan={8} style={{ padding: 'var(--space-3) var(--space-4)', background: 'var(--surface-2)' }}>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 'var(--space-4)' }}>
                    <div>
                        <ProteinBadges proteins={epoch.target_proteins} label="Target" variant="accent" />
                        <div style={{ marginTop: 'var(--space-2)' }}>
                            <ProteinBadges proteins={epoch.antitarget_proteins} label="Antitarget" variant="warning" />
                        </div>
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 'var(--space-3)', fontSize: 'var(--text-sm)' }}>
                        {epoch.num_molecules != null && (
                            <span className="mono"><strong>Molecules:</strong> {epoch.num_molecules}</span>
                        )}
                        {epoch.antitarget_weight != null && (
                            <span className="mono"><strong>AT Weight:</strong> {epoch.antitarget_weight}</span>
                        )}
                        {epoch.allowed_reaction && (
                            <span className="mono"><strong>Reaction:</strong> {epoch.allowed_reaction}</span>
                        )}
                        {epoch.threshold_to_win != null && (
                            <span className="mono"><strong>Threshold:</strong> {epoch.threshold_to_win}</span>
                        )}
                    </div>
                </div>
            </td>
        </tr>
    );
}

export default function EpochsPage() {
    const toast = useToast();
    const { data, loading, error, refetch } = useApi(() => api.epochs.list(0, 100));
    const [expandedId, setExpandedId] = useState(null);
    const [collecting, setCollecting] = useState(false);
    const [epochInput, setEpochInput] = useState('');
    const [inputPanel, setInputPanel] = useState(null);
    const [loadingInput, setLoadingInput] = useState(null);
    const [actionLoading, setActionLoading] = useState(null);

    const handleCollect = async () => {
        try {
            setCollecting(true);
            const body = epochInput.trim() ? { epoch_number: parseInt(epochInput.trim(), 10) } : {};
            await api.epochs.collect(body);
            setEpochInput('');
            toast.success('Epoch collected successfully');
            refetch();
        } catch (err) {
            toast.error(`Collection failed: ${err.message}`);
        } finally {
            setCollecting(false);
        }
    };

    const handleDelete = async (e, epochNumber) => {
        e.stopPropagation();
        if (!confirm(`Delete epoch #${epochNumber}? This cannot be undone.`)) return;
        try {
            setActionLoading(epochNumber);
            await api.epochs.delete(epochNumber);
            toast.success(`Epoch #${epochNumber} deleted`);
            refetch();
        } catch (err) {
            toast.error(`Delete failed: ${err.message}`);
        } finally {
            setActionLoading(null);
        }
    };

    const handleGetInput = async (e, epochNumber) => {
        e.stopPropagation();
        try {
            setLoadingInput(epochNumber);
            const inputData = await api.epochs.getInput(epochNumber);
            setInputPanel({ epochNumber, data: inputData });
        } catch (err) {
            toast.error(`Failed to get input: ${err.message}`);
        } finally {
            setLoadingInput(null);
        }
    };

    const [page, setPage] = useState(1);
    const PAGE_SIZE = 10;

    const epochs = data?.epochs ?? [];
    const totalPages = Math.max(1, Math.ceil(epochs.length / PAGE_SIZE));
    const pagedEpochs = useMemo(
        () => epochs.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE),
        [epochs, page]
    );

    // Close expanded row if it leaves the current page
    useEffect(() => {
        if (expandedId == null) return;
        if (!pagedEpochs.find((e) => e.id === expandedId)) setExpandedId(null);
    }, [pagedEpochs, expandedId]);

    const latestEpoch = data?.epochs?.[0]?.epoch_number;
    const oldestEpoch = data?.epochs?.[data.epochs.length - 1]?.epoch_number;
    const epochsWithInput = data?.epochs?.filter((e) => e.has_input_data)?.length || 0;

    return (
        <>
            <PageHeader title="Epochs" subtitle="Subnet 68 competition data from Blueprint API">
                <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                    <input
                        type="number"
                        placeholder="Epoch # (latest)"
                        value={epochInput}
                        onChange={(e) => setEpochInput(e.target.value)}
                        style={{
                            width: '130px', padding: '6px 10px',
                            background: 'var(--surface-2)', border: '1px solid var(--border)',
                            borderRadius: 'var(--radius-sm)', color: 'var(--text-primary)',
                            fontFamily: 'var(--font-mono)', fontSize: 'var(--text-sm)',
                        }}
                        onKeyDown={(e) => e.key === 'Enter' && handleCollect()}
                    />
                    <button className="btn-primary btn" onClick={handleCollect} disabled={collecting}>
                        {collecting ? (
                            <><span className="spinner" /> Collecting…</>
                        ) : (
                            <><RefreshCw size={14} /> Collect Epoch</>
                        )}
                    </button>
                </div>
            </PageHeader>

            <ErrorBanner errors={[error && 'Epoch Data']} onRetry={refetch} />

            {loading && <LoadingBar />}

            <div className="stat-grid">
                <StatCard label="Total Epochs" value={data?.count ?? 0} variant="accent" />
                <StatCard label="Latest Epoch" value={latestEpoch ? `#${latestEpoch}` : '—'} variant="info" />
                <StatCard
                    label="Range"
                    value={oldestEpoch && latestEpoch ? `${oldestEpoch}–${latestEpoch}` : '—'}
                />
                <StatCard label="With Input Data" value={epochsWithInput} variant="success" />
            </div>

            {data?.epochs?.length > 0 ? (
                <div className="card">
                    <div className="table-container">
                        <table>
                            <thead>
                                <tr>
                                    <th></th>
                                    <th>Epoch #</th>
                                    <th>Best Score</th>
                                    <th>Best UID</th>
                                    <th>Proteins</th>
                                    <th>Miners</th>
                                    <th>Source</th>
                                    <th>Input</th>
                                    <th></th>
                                </tr>
                            </thead>
                            <tbody>
                                {pagedEpochs.map((e) => (
                                    <Fragment key={e.id}>
                                        <tr
                                            onClick={() => setExpandedId(expandedId === e.id ? null : e.id)}
                                            onKeyDown={(ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); setExpandedId(expandedId === e.id ? null : e.id); } }}
                                            tabIndex={0}
                                            role="button"
                                            style={{ cursor: 'pointer' }}
                                            className={expandedId === e.id ? 'row-expanded' : ''}
                                        >
                                            <td style={{ width: '28px', textAlign: 'center' }}>
                                                {expandedId === e.id ? '▼' : '▶'}
                                            </td>
                                            <td className="mono" style={{ color: 'var(--accent)' }}>{e.epoch_number}</td>
                                            <td className="mono">{e.best_score?.toFixed(4) ?? '—'}</td>
                                            <td className="mono">{e.best_uid ?? '—'}</td>
                                            <td className="mono">
                                                {e.target_proteins?.length ?? 0}T / {e.antitarget_proteins?.length ?? 0}AT
                                            </td>
                                            <td className="mono">{e.miner_count ?? '—'}</td>
                                            <td>
                                                <span className={`badge ${e.source === 'blueprint' ? 'accent' : 'neutral'}`}>
                                                    {e.source || 'legacy'}
                                                </span>
                                            </td>
                                            <td>
                                                <button
                                                    className="btn btn-sm"
                                                    onClick={(ev) => handleGetInput(ev, e.epoch_number)}
                                                    disabled={loadingInput === e.epoch_number}
                                                    title={e.has_input_data ? 'View cached input.json' : 'Build input.json (resolves protein sequences)'}
                                                    style={{ minWidth: '60px' }}
                                                >
                                                    {loadingInput === e.epoch_number ? (
                                                        <span className="spinner" />
                                                    ) : e.has_input_data ? (
                                                        <><FileText size={14} /> View</>
                                                    ) : (
                                                        <><Wrench size={14} /> Build</>
                                                    )}
                                                </button>
                                            </td>
                                            <td>
                                                <button
                                                    className="btn btn-sm"
                                                    onClick={(ev) => handleDelete(ev, e.epoch_number)}
                                                    disabled={actionLoading === e.epoch_number}
                                                    title="Delete this epoch"
                                                    style={{ color: 'var(--accent-red)' }}
                                                >
                                                    {actionLoading === e.epoch_number ? (
                                                        <span className="spinner" />
                                                    ) : <Trash2 size={14} />}
                                                </button>
                                            </td>
                                        </tr>
                                        {expandedId === e.id && <EpochDetailRow key={`detail-${e.id}`} epoch={e} />}
                                    </Fragment>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </div>
            ) : !loading ? (
                <EmptyState icon={<RefreshCw size={28} />} text="No epochs collected yet. Click 'Collect Epoch' to start." />
            ) : null}

            {totalPages > 1 && (
                <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', padding: 'var(--space-3) 0' }}>
                    <button className="btn btn-sm btn-ghost" onClick={() => setPage(1)} disabled={page === 1}>«</button>
                    <button className="btn btn-sm btn-ghost" onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page === 1}>← Prev</button>
                    <span className="mono" style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)', minWidth: 80, textAlign: 'center' }}>
                        {page} / {totalPages}
                    </span>
                    <button className="btn btn-sm btn-ghost" onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page === totalPages}>Next →</button>
                    <button className="btn btn-sm btn-ghost" onClick={() => setPage(totalPages)} disabled={page === totalPages}>»</button>
                </div>
            )}

            {inputPanel && (
                <InputPanel
                    data={inputPanel.data}
                    epochNumber={inputPanel.epochNumber}
                    onClose={() => setInputPanel(null)}
                />
            )}
        </>
    );
}
