import { useState, useEffect } from 'react';
import { api } from '../../api/client';
import { LoadingBar } from '../Shared';

export default function RankingTab({ epochs, onSelectVersion }) {
    const [selectedEpoch, setSelectedEpoch] = useState(null);
    const [ranking, setRanking] = useState({ data: null, loading: false, error: null });

    // Default to most recent epoch
    useEffect(() => {
        if (!selectedEpoch && epochs?.length) {
            setSelectedEpoch(epochs[0].epoch_number);
        }
    }, [epochs, selectedEpoch]);

    // Fetch ranking when epoch changes
    useEffect(() => {
        if (!selectedEpoch) return;
        setRanking({ data: null, loading: true, error: null });
        api.miners.ranking(selectedEpoch)
            .then(data => setRanking({ data, loading: false, error: null }))
            .catch(err => setRanking({ data: null, loading: false, error: err.message }));
    }, [selectedEpoch]);

    const entries = ranking.data?.entries || [];

    return (
        <div>
            {/* Epoch selector */}
            <div style={{ marginBottom: 'var(--space-3)', display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                <label style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)' }}>Epoch:</label>
                <select
                    value={selectedEpoch || ''}
                    onChange={e => setSelectedEpoch(Number(e.target.value))}
                    style={{
                        background: 'var(--surface-2)', color: 'var(--text-primary)',
                        border: '1px solid var(--border)', borderRadius: 'var(--radius-sm)',
                        padding: '4px 8px', fontSize: 'var(--text-sm)', fontFamily: 'var(--font-mono)',
                    }}
                >
                    {(epochs || []).map(ep => (
                        <option key={ep.epoch_number} value={ep.epoch_number}>
                            {ep.epoch_number}
                        </option>
                    ))}
                </select>
                {ranking.data?.winner_score != null && (
                    <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
                        Winner: {ranking.data.winner_score.toFixed(4)}
                    </span>
                )}
            </div>

            {ranking.loading && <LoadingBar />}
            {ranking.error && (
                <div style={{ color: 'var(--red, #ef4444)', fontSize: 'var(--text-sm)', marginBottom: 'var(--space-2)' }}>
                    {ranking.error}
                </div>
            )}

            {/* Ranking table */}
            {!ranking.loading && entries.length > 0 && (
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 'var(--text-sm)' }}>
                    <thead>
                        <tr style={{ borderBottom: '1px solid var(--border)', color: 'var(--text-muted)', textAlign: 'left' }}>
                            <th style={{ padding: '8px 12px', width: '50px' }}>#</th>
                            <th style={{ padding: '8px 12px' }}>Miner</th>
                            <th style={{ padding: '8px 12px', textAlign: 'right' }}>Pool Avg</th>
                            <th style={{ padding: '8px 12px', textAlign: 'right' }}>Pool Max</th>
                            <th style={{ padding: '8px 12px', textAlign: 'right' }}>Runs</th>
                        </tr>
                    </thead>
                    <tbody>
                        {entries.map(e => (
                            <tr
                                key={e.name}
                                role={e.is_winner ? undefined : 'button'}
                                tabIndex={e.is_winner ? undefined : 0}
                                onClick={() => !e.is_winner && onSelectVersion?.(e.name)}
                                onKeyDown={ev => { if (!e.is_winner && (ev.key === 'Enter' || ev.key === ' ')) { ev.preventDefault(); onSelectVersion?.(e.name); } }}
                                style={{
                                    borderBottom: '1px solid var(--border)',
                                    background: e.is_winner ? 'rgba(251, 191, 36, 0.08)' : 'transparent',
                                    cursor: e.is_winner ? 'default' : 'pointer',
                                }}
                            >
                                <td style={{ padding: '8px 12px', fontFamily: 'var(--font-mono)', color: 'var(--text-muted)' }}>
                                    {e.rank}
                                </td>
                                <td style={{ padding: '8px 12px', fontFamily: 'var(--font-mono)', fontWeight: e.is_winner ? 600 : 400 }}>
                                    {e.is_winner ? '\u{1F3C6} ' : ''}{e.name}
                                </td>
                                <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                    {e.pool_avg != null ? e.pool_avg.toFixed(4) : '\u2014'}
                                </td>
                                <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                    {e.pool_max != null ? e.pool_max.toFixed(4) : '\u2014'}
                                </td>
                                <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)', color: 'var(--text-muted)' }}>
                                    {e.run_count ?? '\u2014'}
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            )}

            {!ranking.loading && entries.length === 0 && selectedEpoch && (
                <div style={{ textAlign: 'center', color: 'var(--text-muted)', padding: 'var(--space-6)' }}>
                    No completed runs for epoch {selectedEpoch}
                </div>
            )}
        </div>
    );
}
