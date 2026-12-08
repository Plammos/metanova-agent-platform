import { useState, useEffect } from 'react';
import { StatusBadge, LoadingBar, EmptyState } from '../Shared';
import { api } from '../../api/client';
import { FileText, FlaskConical, Medal, Calendar } from 'lucide-react';

export default function ChangelogTab() {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        (async () => {
            try {
                setData(await api.miners.changelog());
            } catch (e) {
                console.error('ChangelogTab fetch error:', e);
                setData({ entries: [] });
            } finally {
                setLoading(false);
            }
        })();
    }, []);

    if (loading) return <LoadingBar />;
    if (!data?.entries?.length) return <EmptyState icon={<FileText size={28} />} text="No versions in changelog. Import your registry first." />;

    return (
        <div className="card">
            <div className="card-header">
                <span className="card-title">Version Evolution</span>
            </div>
            <div style={{ padding: 'var(--space-4)' }}>
                {data.entries.map((entry, i) => (
                    <div key={entry.version_name} style={{
                        position: 'relative',
                        paddingLeft: 'var(--space-6)',
                        paddingBottom: 'var(--space-5)',
                        borderLeft: i < data.entries.length - 1 ? '2px solid var(--border)' : '2px solid transparent',
                    }}>
                        {/* Timeline dot */}
                        <div style={{
                            position: 'absolute', left: '-6px', top: '2px',
                            width: '10px', height: '10px', borderRadius: '50%',
                            background: entry.status === 'champion' ? 'var(--accent)' : entry.status === 'baseline' ? 'var(--emerald)' : 'var(--border-strong)',
                            boxShadow: entry.status === 'champion' ? '0 0 8px var(--accent)' : 'none',
                        }} />

                        <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', marginBottom: 'var(--space-1)' }}>
                            <strong style={{ fontFamily: 'var(--font-mono)' }}>{entry.version_name}</strong>
                            <StatusBadge status={entry.status} />
                            {entry.hypothesis && (
                                <span className="badge" style={{ background: 'rgba(14,165,233,0.15)', color: '#0ea5e9', fontSize: 'var(--text-xs)' }}>
                                    {entry.hypothesis}
                                </span>
                            )}
                        </div>

                        {entry.mutation && (
                            <div style={{
                                fontFamily: 'var(--font-mono)', fontSize: 'var(--text-sm)',
                                color: 'var(--text-secondary)', marginBottom: 'var(--space-1)',
                            }}>
                                ↳ {entry.mutation}
                            </div>
                        )}

                        {entry.notes && (
                            <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)', margin: '0 0 var(--space-1)' }}>
                                {entry.notes}
                            </p>
                        )}

                        <div style={{ display: 'flex', gap: 'var(--space-4)', fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}><Calendar size={12} /> {entry.created_at ? new Date(entry.created_at).toLocaleDateString() : '—'}</span>
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}><FlaskConical size={12} /> {entry.run_count} runs</span>
                            {entry.best_score != null && <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}><Medal size={12} /> best: {entry.best_score.toFixed(4)}</span>}
                            {entry.parent_name && <span>↑ from {entry.parent_name}</span>}
                        </div>
                    </div>
                ))}
            </div>
        </div>
    );
}
