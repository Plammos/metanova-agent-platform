import { useState, useEffect, useCallback, useMemo } from 'react';
import { useApi } from '../hooks/useApi';
import { api } from '../api/client';
import { PageHeader, LoadingBar, ErrorBanner, RefreshButton, StatusBadge } from '../components/Shared';
import { RunsPanel, CompareView, ExperimentTab, ChangelogTab, RankingTab } from '../components/minerlab';
import CodeViewer from '../components/CodeViewer';
import { Play, Code, FlaskConical, FileText, Medal, Crown, Square } from 'lucide-react';

/* ── Status config ────────────────────────────────────────── */
const statusColors = {
    baseline: 'var(--emerald)',
    champion: 'var(--accent)',
    candidate: 'var(--amber, #f59e0b)',
    retired: 'var(--text-muted)',
};

const STATUS_ORDER = ['champion', 'candidate', 'baseline', 'retired'];

const DETAIL_TABS = [
    { key: 'runs', icon: Play, label: 'Runs' },
    { key: 'code', icon: Code, label: 'Code' },
    { key: 'strategy', icon: FlaskConical, label: 'Experiments' },
    { key: 'changelog', icon: FileText, label: 'Change Log' },
    { key: 'ranking', icon: Medal, label: 'Ranking' },
];

/* ── Page ──────────────────────────────────────────────────── */
export default function MinerLabPage() {
    const [selectedVersion, setSelectedVersion] = useState(null);
    const [detailTab, setDetailTab] = useState('runs');
    const [compareRunIds, setCompareRunIds] = useState(null);
    const [versionSearch, setVersionSearch] = useState('');

    // Core data
    const versions = useApi(() => api.miners.list());
    const epochs = useApi(() => api.epochs.list(0, 100));

    // Runs for selected version
    const [runs, setRuns] = useState({ data: null, loading: false, error: null });

    const fetchRuns = useCallback(async (vName) => {
        if (!vName) return;
        setRuns({ data: null, loading: true, error: null });
        try {
            const res = await api.benchmarks.list({ miner_version: vName, limit: 100 });
            setRuns({ data: res, loading: false, error: null });
        } catch (e) {
            setRuns({ data: null, loading: false, error: e.message });
        }
    }, []);

    // Auto-select first version
    useEffect(() => {
        if (!selectedVersion && versions.data?.versions?.length) {
            const sorted = [...versions.data.versions].sort(
                (a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status)
            );
            setSelectedVersion(sorted[0].name);
        }
    }, [versions.data, selectedVersion]);

    // Fetch runs when version changes
    useEffect(() => {
        if (selectedVersion) fetchRuns(selectedVersion);
    }, [selectedVersion, fetchRuns]);

    /* ── Actions ──────────────────────────────────────────── */
    const handlePromote = async (name) => {
        const current = versions.data?.versions?.find(v => v.status === 'champion');
        const msg = current
            ? `Promote ${name} to CHAMPION?\n\nThis will retire the current champion (${current.name}).`
            : `Promote ${name} to CHAMPION?`;
        if (!window.confirm(msg)) return;
        try {
            await api.miners.promote(name);
            refetchAll();
        } catch (err) { alert(`Promote failed: ${err.message}`); }
    };

    const handleRetire = async (name) => {
        if (!window.confirm(`Retire version ${name}? This cannot be easily undone.`)) return;
        try {
            await api.miners.updateStatus(name, 'retired');
            refetchAll();
        } catch (err) { alert(`Retire failed: ${err.message}`); }
    };

    const handleBenchmark = async (name) => {
        const vName = name || selectedVersion;
        const versionObj = versions.data?.versions?.find(v => v.name === vName);
        if (!versionObj) { alert(`Version ${vName} not found.`); return; }
        const epochStr = window.prompt(`Launch benchmark for ${vName}\n\nEnter epoch number:`);
        if (!epochStr) return;
        const epoch = parseInt(epochStr, 10);
        if (isNaN(epoch) || epoch <= 0) { alert('Invalid epoch number.'); return; }
        try {
            const instancesRes = await api.instances.list();
            const readyInstance = instancesRes.instances.find(i => i.status === 'ready' || i.status === 'active');
            if (!readyInstance) { alert('No ready instances found.'); return; }
            const result = await api.benchmarks.run({
                epoch_number: epoch,
                instance_id: readyInstance.id,
                code_source: 'miner_version',
                miner_version_id: versionObj.id,
            });
            alert(`Benchmark started! Run ID: ${result.id}`);
            fetchRuns(vName);
        } catch (err) { alert(`Benchmark failed: ${err.message}`); }
    };

    const refetchAll = () => {
        versions.refetch();
        if (selectedVersion) fetchRuns(selectedVersion);
    };

    const sortedVersions = [...(versions.data?.versions || [])].sort(
        (a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status)
    );

    const filteredVersions = useMemo(
        () => sortedVersions.filter(v => !versionSearch || v.name.toLowerCase().includes(versionSearch.toLowerCase())),
        [sortedVersions, versionSearch]
    );

    const selectedVersionData = versions.data?.versions?.find(v => v.name === selectedVersion);
    const versionRuns = runs.data?.runs || [];

    /* ── Render ────────────────────────────────────────────── */
    return (
        <>
            <PageHeader title="Miner Lab" subtitle="Version-centric benchmarking & analysis">
                <RefreshButton onClick={refetchAll} />
            </PageHeader>

            <ErrorBanner
                errors={[versions.error && 'Versions', runs.error && 'Runs']}
                onRetry={refetchAll}
            />

            {/* Master-Detail Layout */}
            <div className="minerlab-layout" style={{
                minHeight: '500px',
            }}>
                {/* ─── Sidebar ─────────────────────────── */}
                <div className="styled-scrollbar" style={{
                    display: 'flex', flexDirection: 'column', gap: 'var(--space-2)',
                    maxHeight: 'calc(100vh - 200px)', overflowY: 'auto',
                    paddingRight: 'var(--space-2)',
                }}>
                    <div style={{
                        fontSize: 'var(--text-xs)', color: 'var(--text-muted)',
                        textTransform: 'uppercase', letterSpacing: '0.05em',
                        padding: '0 var(--space-2)', marginBottom: 'var(--space-1)',
                        fontWeight: 600,
                    }}>
                        Versions ({filteredVersions.length}{versionSearch ? ` / ${sortedVersions.length}` : ''})
                    </div>

                    <input
                        className="form-input"
                        placeholder="Search versions..."
                        value={versionSearch}
                        onChange={e => setVersionSearch(e.target.value)}
                        style={{
                            width: '100%',
                            marginBottom: 'var(--space-3)',
                            fontSize: 'var(--text-xs)',
                            padding: 'var(--space-2) var(--space-3)',
                        }}
                    />

                    {versions.loading ? <LoadingBar /> : filteredVersions.map(v => (
                        <div
                            key={v.name}
                            className={`version-item${v.name === selectedVersion ? ' version-item--active' : ''}`}
                            role="button"
                            tabIndex={0}
                            onClick={() => { setSelectedVersion(v.name); setDetailTab('runs'); setCompareRunIds(null); }}
                            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelectedVersion(v.name); setDetailTab('runs'); setCompareRunIds(null); } }}
                            style={{
                                display: 'flex', alignItems: 'center', gap: 'var(--space-2)',
                                padding: 'var(--space-2) var(--space-3)',
                                background: v.name === selectedVersion ? 'var(--surface-3)' : 'transparent',
                                border: v.name === selectedVersion
                                    ? `1px solid ${statusColors[v.status] || 'var(--border)'}`
                                    : '1px solid transparent',
                                borderRadius: 'var(--radius-sm)',
                                cursor: 'pointer',
                                width: '100%',
                                textAlign: 'left',
                                color: 'var(--text-primary)',
                                transition: 'all 0.15s ease',
                                position: 'relative',
                                overflow: 'hidden',
                                flexShrink: 0,
                            }}
                        >
                            {/* Glow dot */}
                            <div style={{
                                width: '8px', height: '8px', borderRadius: '50%', flexShrink: 0,
                                background: statusColors[v.status] || 'var(--border)',
                                boxShadow: `0 0 6px ${statusColors[v.status] || 'transparent'}`,
                            }} />
                            <div style={{ flex: 1, minWidth: 0 }}>
                                <div style={{
                                    fontFamily: 'var(--font-mono)', fontSize: 'var(--text-sm)',
                                    fontWeight: v.name === selectedVersion ? 600 : 400,
                                    whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                                }}>
                                    {v.name}
                                </div>
                                <div style={{
                                    fontSize: '10px', color: 'var(--text-muted)',
                                    display: 'flex', gap: 'var(--space-2)', alignItems: 'center',
                                }}>
                                    <StatusBadge status={v.status} />
                                    {v.best_score != null && (
                                        <span style={{ fontFamily: 'var(--font-mono)' }}>
                                            {v.best_score.toFixed(4)}
                                        </span>
                                    )}
                                </div>
                            </div>
                            {v.run_count > 0 && (
                                <span style={{
                                    fontSize: '10px', color: 'var(--text-muted)',
                                    fontFamily: 'var(--font-mono)',
                                }}>
                                    {v.run_count}
                                </span>
                            )}
                        </div>
                    ))}
                </div>

                {/* ─── Detail Panel ────────────────────── */}
                <div>
                    {selectedVersionData && (
                        <>
                            {/* Version header */}
                            <div className="card" style={{
                                display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                                marginBottom: 'var(--space-3)', position: 'relative', overflow: 'hidden',
                            }}>
                                <div style={{
                                    position: 'absolute', top: 0, left: 0, right: 0, height: '3px',
                                    background: statusColors[selectedVersionData.status] || 'var(--border)',
                                    boxShadow: `0 0 12px ${statusColors[selectedVersionData.status] || 'transparent'}`,
                                }} />
                                <div>
                                    <h2 style={{ margin: 0, fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xl)' }}>
                                        {selectedVersionData.name}
                                    </h2>
                                    <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', marginTop: '2px' }}>
                                        {selectedVersionData.origin && `from ${selectedVersionData.origin}`}
                                        {selectedVersionData.hypothesis && ` · ${selectedVersionData.hypothesis}`}
                                    </div>
                                </div>
                                <div style={{ display: 'flex', gap: 'var(--space-2)', alignItems: 'center' }}>
                                    <StatusBadge status={selectedVersionData.status} />
                                    {selectedVersionData.status !== 'champion' && selectedVersionData.status !== 'retired' && (
                                        <button className="btn" onClick={() => handlePromote(selectedVersion)}
                                            style={{ fontSize: 'var(--text-xs)', padding: '3px 8px' }}>
                                            <Crown size={12} style={{ marginRight: 4 }} /> Promote
                                        </button>
                                    )}
                                    {selectedVersionData.status !== 'retired' && (
                                        <button className="btn" onClick={() => handleRetire(selectedVersion)}
                                            style={{ fontSize: 'var(--text-xs)', padding: '3px 8px', color: 'var(--red, #ef4444)' }}>
                                            <Square size={12} style={{ marginRight: 4 }} /> Retire
                                        </button>
                                    )}
                                </div>
                            </div>

                            {/* Tab bar */}
                            <div style={{
                                display: 'flex', gap: 'var(--space-1)', marginBottom: 'var(--space-3)',
                                background: 'var(--surface-2)', borderRadius: 'var(--radius-md)', padding: '4px',
                                width: 'fit-content',
                            }}>
                                {DETAIL_TABS.map(t => (
                                    <button key={t.key} onClick={() => { setDetailTab(t.key); setCompareRunIds(null); }}
                                        className="btn"
                                        style={{
                                            padding: '6px 16px', fontSize: 'var(--text-sm)',
                                            background: detailTab === t.key ? 'var(--surface-3)' : 'transparent',
                                            color: detailTab === t.key ? 'var(--text-primary)' : 'var(--text-muted)',
                                            borderRadius: 'var(--radius-sm)',
                                            fontWeight: detailTab === t.key ? 600 : 400,
                                            boxShadow: detailTab === t.key ? '0 0 8px rgba(0,0,0,0.2)' : 'none',
                                        }}
                                    >
                                        {t.icon && <t.icon size={14} style={{ marginRight: 4 }} />}{t.label}
                                    </button>
                                ))}
                            </div>

                            {/* Tab content */}
                            {compareRunIds ? (
                                <CompareView
                                    runIds={compareRunIds}
                                    onClose={() => setCompareRunIds(null)}
                                />
                            ) : (
                                <>
                                    {detailTab === 'runs' && (
                                        <RunsPanel
                                            runs={versionRuns}
                                            loading={runs.loading}
                                            onLaunchBenchmark={() => handleBenchmark(selectedVersion)}
                                            onCompare={(ids) => setCompareRunIds(ids)}
                                        />
                                    )}
                                    {detailTab === 'code' && (
                                        <CodeViewer
                                            versionName={selectedVersion}
                                            allVersions={versions.data?.versions || []}
                                            onClose={() => setDetailTab('runs')}
                                            embedded
                                        />
                                    )}
                                    {detailTab === 'strategy' && (
                                        <ExperimentTab />
                                    )}
                                    {detailTab === 'changelog' && (
                                        <ChangelogTab />
                                    )}
                                    {detailTab === 'ranking' && (
                                        <RankingTab
                                            epochs={epochs.data?.epochs || []}
                                            onSelectVersion={(name) => { setSelectedVersion(name); setDetailTab('runs'); }}
                                        />
                                    )}
                                </>
                            )}
                        </>
                    )}

                    {!selectedVersionData && !versions.loading && (
                        <div className="card" style={{ textAlign: 'center', color: 'var(--text-muted)', padding: 'var(--space-6)' }}>
                            ← Select a version to see details
                        </div>
                    )}
                </div>
            </div>
        </>
    );
}
