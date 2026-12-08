import { useState, useMemo } from 'react';
import {
    ResponsiveContainer,
    BarChart,
    Bar,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    Line,
    ComposedChart,
} from 'recharts';
import { Lightbulb, Microscope, Target } from 'lucide-react';
import { analyticsPanelStyle, analyticsTitleStyle, analyticsStatStyle } from './analyticsStyles';
import { MODE_COLORS, CHART_COLORS } from '../../constants/chartColors';
import { totalFromIterations } from '../../utils/formatters';

const healthDotStyle = (color) => ({
    width: 10, height: 10, borderRadius: '50%',
    background: color, display: 'inline-block', flexShrink: 0,
    boxShadow: `0 0 6px ${color}50`,
});

const HEALTH_COLORS = { good: '#3fb950', warn: '#d29922', critical: '#f85149' };

// Re-export for backward compatibility (files that import from AnalyticsCharts)
export { MODE_COLORS, CHART_COLORS };

/* ── Run Health Card ──────────────────────────────────────── */

export function RunHealthCard({ iterations, dupRate, molPerSec }) {
    const { items, topIssue } = useMemo(() => {
        if (!iterations || iterations.length < 2) return { items: [], topIssue: null };
        const dr = parseFloat(dupRate) || 0;
        const dupHealth = dr < 15 ? { icon: 'good', label: `${dr}%`, tip: 'Healthy' }
            : dr < 30 ? { icon: 'warn', label: `${dr}%`, tip: 'Moderate — consider diversifying' }
                : { icon: 'critical', label: `${dr}%`, tip: 'High — increase temperature / mutation rate' };

        const deltas = iterations.slice(1).map((it, i) => it.pool_avg - iterations[i].pool_avg);
        const lastDeltas = deltas.slice(-3);
        const isImproving = lastDeltas.some(d => d > 0.005);
        const isDeclining = lastDeltas.every(d => d < -0.001);
        const convHealth = isDeclining ? { icon: 'critical', label: 'Declining', tip: 'Score dropping — possible regression' }
            : isImproving ? { icon: 'good', label: 'Improving', tip: 'Still gaining' }
                : { icon: 'warn', label: 'Plateau', tip: 'Consider stopping early or changing strategy' };

        const mps = parseFloat(molPerSec) || 0;
        const thruHealth = mps > 30 ? { icon: 'good', label: `${mps}`, tip: 'Good throughput' }
            : mps > 15 ? { icon: 'warn', label: `${mps}`, tip: 'Moderate — check batch size' }
                : { icon: 'critical', label: `${mps}`, tip: 'Low — verify GPU util and batch size' };

        const totalGen = iterations.reduce((s, it) => s + it.gen_time_s, 0);
        const totalScore = iterations.reduce((s, it) => s + it.score_time_s, 0);
        const scorePct = totalGen + totalScore > 0 ? (totalScore / (totalGen + totalScore)) * 100 : 0;
        const timeHealth = scorePct < 60 ? { icon: 'good', label: `${scorePct.toFixed(0)}% score`, tip: 'Balanced workload' }
            : scorePct < 75 ? { icon: 'warn', label: `${scorePct.toFixed(0)}% score`, tip: 'Scoring dominant' }
                : { icon: 'critical', label: `${scorePct.toFixed(0)}% score`, tip: 'Scoring bottleneck — optimize evaluator' };

        // Entropy health — based on validator gate (0.25)
        const entropies = iterations.map(it => it.pool_entropy).filter(v => v != null && v > 0);
        const minEntropy = entropies.length > 0 ? Math.min(...entropies) : null;
        const avgEntropy = entropies.length > 0 ? entropies.reduce((a, b) => a + b, 0) / entropies.length : null;
        const ENTROPY_GATE = 0.25;
        const entropyHealth = minEntropy == null
            ? null
            : minEntropy < ENTROPY_GATE ? { icon: 'critical', label: `min ${minEntropy.toFixed(3)}`, tip: `Entropy dropped below gate ${ENTROPY_GATE} — submissions discarded` }
            : minEntropy < ENTROPY_GATE + 0.05 ? { icon: 'warn', label: `min ${minEntropy.toFixed(3)}`, tip: `Entropy near gate ${ENTROPY_GATE} — risk of discard` }
                : { icon: 'good', label: `avg ${avgEntropy.toFixed(3)}`, tip: 'Entropy safely above gate' };

        const _items = [
            { ...dupHealth, name: 'Duplicates' },
            { ...convHealth, name: 'Convergence' },
            { ...thruHealth, name: 'Throughput' },
            { ...timeHealth, name: 'Time Eff.' },
        ];
        if (entropyHealth) _items.push({ ...entropyHealth, name: 'Entropy' });

        // V10: Exploit dominance + plateau depth (only shown when mode data is available)
        const hasV10Data = iterations.some(it => it.mode && it.mode !== '');
        if (hasV10Data) {
            const exploitIters = iterations.filter(it => ['EXPLOIT', 'ESCAPE', 'BROAD_RESET', 'SURROGATE'].includes(it.mode)).length;
            const exploitPct = Math.round((exploitIters / iterations.length) * 100);
            const exploitHealth = exploitPct < 30 ? { icon: 'good', label: `${exploitPct}%`, tip: 'Healthy exploration balance' }
                : exploitPct < 50 ? { icon: 'warn', label: `${exploitPct}%`, tip: 'Exploit-heavy — watch for premature convergence' }
                    : { icon: 'critical', label: `${exploitPct}%`, tip: 'Exploit dominated — likely cause of plateau (v9 pattern)' };
            _items.push({ ...exploitHealth, name: 'Exploit Dom.' });

            const maxNI = Math.max(...iterations.map(it => it.no_improvement_counter ?? 0));
            // C-series NI is a sub-iteration counter (100s-1000s), not loop-level (0-20)
            const C_SERIES_MODES = new Set(['DJA+TABU', 'DPEX_DJA', 'FAISS+TABU', 'INIT']);
            const isCseries = iterations.some(it => C_SERIES_MODES.has(it.mode));
            const plateauHealth = isCseries
                ? { icon: 'good', label: `${maxNI}`, tip: 'C-series NI is sub-iteration counter (normal range)' }
                : maxNI < 4 ? { icon: 'good', label: `${maxNI}`, tip: 'No deep plateau detected' }
                : maxNI < 8 ? { icon: 'warn', label: `${maxNI}`, tip: 'Moderate plateau — monitor' }
                    : { icon: 'critical', label: `${maxNI}`, tip: 'Deep plateau — exploit triggered too early or too often' };
            _items.push({ ...plateauHealth, name: isCseries ? 'Max NI (sub-iter)' : 'Plateau Depth' });
        }

        const _topIssue = _items.find(i => i.icon === 'critical') || _items.find(i => i.icon === 'warn');

        return { items: _items, topIssue: _topIssue };
    }, [iterations, dupRate, molPerSec]);

    if (!iterations || iterations.length < 2) return null;

    return (
        <div style={{ ...analyticsPanelStyle, padding: '12px 16px' }}>
            <div style={{ display: 'flex', gap: '16px', alignItems: 'center', flexWrap: 'wrap' }}>
                {items.map(item => (
                    <div key={item.name} style={{ display: 'flex', alignItems: 'center', gap: '6px', minWidth: '120px' }}>
                        <span style={healthDotStyle(HEALTH_COLORS[item.icon])} />
                        <div>
                            <div style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                                {item.name}
                            </div>
                            <div style={{ ...analyticsStatStyle, color: 'rgba(255,255,255,0.85)' }}>{item.label}</div>
                        </div>
                    </div>
                ))}
                {topIssue && (
                    <div style={{ marginLeft: 'auto', fontSize: '11px', color: topIssue.icon === 'critical' ? 'var(--error)' : 'var(--warning)', fontStyle: 'italic', maxWidth: '300px', display: 'flex', alignItems: 'center', gap: '4px' }}>
                        <Lightbulb size={14} /> {topIssue.tip}
                    </div>
                )}
            </div>
        </div>
    );
}

/* ── Quality & Efficiency Chart ───────────────────────────── */

export function QualityChart({ iterations }) {
    if (!iterations || iterations.length < 2) return null;

    const data = iterations.map(it => ({
        iteration: it.iteration,
        // Prefer dup_ratio directly (reliable for both cumulative and per-iter miners)
        dupPct: it.dup_ratio != null ? parseFloat((it.dup_ratio * 100).toFixed(1))
            : it.mol_generated > 0 ? parseFloat(Math.min((it.mol_seen_before / it.mol_generated) * 100, 100).toFixed(1)) : 0,
        molPerSec: it.duration_s > 0 ? parseFloat((it.mol_generated / it.duration_s).toFixed(1)) : 0,
    }));

    // Drop last iteration (partial / cut by timeout)
    const chartData = data.length > 2 ? data.slice(0, -1) : data;

    // Use last scored iteration's dup_ratio for summary (avoids cumulative/sum mismatch)
    const lastDupIter = [...iterations].reverse().find(it => it.dup_ratio > 0);
    const avgDupPct = lastDupIter ? (lastDupIter.dup_ratio * 100).toFixed(1) : '0';
    const avgMolPerSec = iterations.length > 0
        ? (iterations.reduce((s, it) => s + (it.duration_s > 0 ? it.mol_generated / it.duration_s : 0), 0) / iterations.length).toFixed(1)
        : '0';

    const dupPcts = chartData.map(d => d.dupPct);
    const trend = dupPcts.length >= 3
        ? (dupPcts[dupPcts.length - 1] > dupPcts[0] + 5 ? '↗️ Rising' : dupPcts[dupPcts.length - 1] < dupPcts[0] - 5 ? '↘️ Falling' : '➡️ Stable')
        : '—';

    const maxMolPerSec = Math.max(...chartData.map(d => d.molPerSec), 1);

    // Smart tick interval for large datasets
    const count = chartData.length;
    const tickInterval = count <= 30 ? 0 : count <= 80 ? Math.round(count / 20) : count <= 200 ? Math.round(count / 15) : Math.round(count / 12);
    const hideDots = count > 80;

    return (
        <div style={analyticsPanelStyle}>
            <div style={{ ...analyticsTitleStyle, flexWrap: 'wrap', gap: 8 }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}><Microscope size={16} /> Quality & Efficiency</span>
                <div style={{ display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap' }}>
                    <span style={{ ...analyticsStatStyle, color: 'var(--error)' }}>Avg Dup: {avgDupPct}%</span>
                    <span style={{ ...analyticsStatStyle, color: 'rgba(255,255,255,0.65)' }}>Trend: {trend}</span>
                    <span style={{ ...analyticsStatStyle, color: '#34d399' }}>Avg: {avgMolPerSec} mol/s</span>
                </div>
            </div>
            <ResponsiveContainer width="100%" height={160}>
                <ComposedChart data={chartData} margin={{ top: 5, right: 10, left: 0, bottom: 5 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
                    <XAxis dataKey="iteration" tick={{ fill: 'rgba(255,255,255,0.6)', fontSize: 10 }} axisLine={{ stroke: 'rgba(255,255,255,0.08)' }} tickLine={false} interval={tickInterval} />
                    <YAxis yAxisId="left" domain={[0, 100]} tick={{ fill: 'rgba(255,255,255,0.6)', fontSize: 10, fontFamily: 'var(--font-mono)' }} axisLine={false} tickLine={false} width={35} tickFormatter={v => `${v}%`} />
                    <YAxis yAxisId="right" orientation="right" domain={[0, maxMolPerSec * 1.3]} tick={{ fill: 'rgba(255,255,255,0.55)', fontSize: 10, fontFamily: 'var(--font-mono)' }} axisLine={false} tickLine={false} width={40} tickFormatter={v => `${Math.round(v)}`} />
                    <Tooltip
                        contentStyle={{ background: '#0f172a', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 8, fontSize: 11, fontFamily: 'var(--font-mono)', color: '#e6edf3' }}
                        formatter={(value, name) => {
                            if (name === 'dupPct') return [`${value}%`, 'Dup Rate'];
                            return [`${value} mol/s`, 'Throughput'];
                        }}
                        labelFormatter={l => `Iteration ${l}`}
                    />
                    <Bar yAxisId="left" dataKey="dupPct" fill={CHART_COLORS.red} opacity={0.7} radius={[2, 2, 0, 0]} name="dupPct" />
                    <Line yAxisId="right" type="monotone" dataKey="molPerSec" stroke="#34d399" strokeWidth={2} dot={hideDots ? false : { r: 2.5, fill: '#34d399' }} name="molPerSec" />
                </ComposedChart>
            </ResponsiveContainer>
            <div style={{ display: 'flex', justifyContent: 'center', gap: '16px', marginTop: '4px', fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>
                <span>■ <span style={{ color: CHART_COLORS.red }}>Dup %</span></span>
                <span>┄ <span style={{ color: '#34d399' }}>Mol/s</span></span>
            </div>
        </div>
    );
}

/* ── Strategy Timeline (V10) ─────────────────────────────── */

const MODE_LABELS = {
    GA: 'GA', SYNTHON: 'SYN', EXPLOIT: 'EXP',
    ESCAPE: 'ESC', BROAD_RESET: 'RST', SIMILARITY: 'SIM',
    FILTER: 'FIL', SURROGATE: 'SUR', FINAL: 'FIN',
    INIT: 'INI', DJA: 'DJA', DJA_TABU: 'D+T',
    'DJA+TABU': 'D+T', DPEX_DJA: 'DJA', 'FAISS+TABU': 'F+T',
};

export function StrategyTimeline({ iterations }) {
    const [expandedBlocks, setExpandedBlocks] = useState({});
    const [allExpanded, setAllExpanded] = useState(false);

    // Group consecutive iterations with the same mode into blocks
    const blocks = useMemo(() => {
        if (!iterations || iterations.length < 2) return null;
        const hasV10Data = iterations.some(it => it.mode && it.mode !== '');
        if (!hasV10Data) return null;
        const result = [];
        let current = null;
        iterations.forEach(it => {
            const mode = it.mode || 'GA';
            if (current && current.mode === mode) {
                current.iterations.push(it);
                current.end = it.iteration;
            } else {
                current = { mode, start: it.iteration, end: it.iteration, iterations: [it] };
                result.push(current);
            }
        });
        return result;
    }, [iterations]);

    if (!blocks) return null;

    // Summary stats (unchanged logic)
    const modeCounts = {};
    iterations.forEach(it => {
        const m = it.mode || 'GA';
        modeCounts[m] = (modeCounts[m] || 0) + 1;
    });
    const dominant = Object.entries(modeCounts).sort((a, b) => b[1] - a[1])[0]?.[0] || 'GA';
    const exploitPct = Math.round(((modeCounts['EXPLOIT'] || 0) + (modeCounts['ESCAPE'] || 0) + (modeCounts['BROAD_RESET'] || 0) + (modeCounts['SURROGATE'] || 0)) / iterations.length * 100);

    const COMPACT_THRESHOLD = 50;
    const useCompact = iterations.length >= COMPACT_THRESHOLD;

    const toggleBlock = (idx) => {
        if (allExpanded) return;
        setExpandedBlocks(prev => ({ ...prev, [idx]: !prev[idx] }));
    };

    const toggleAll = () => {
        setAllExpanded(prev => !prev);
        setExpandedBlocks({});
    };

    // Render a single iteration cell (reused in expanded blocks and non-compact mode)
    const renderCell = (it) => {
        const mode = it.mode || 'GA';
        const color = MODE_COLORS[mode] || '#6b7280';
        const ni = it.no_improvement_counter >= 0 ? it.no_improvement_counter : null;
        const exploitYield = it.exploit_yield > 0 ? it.exploit_yield.toFixed(4) : null;
        const tip = [
            `Iter ${it.iteration}: ${mode}`,
            ni !== null ? `NI: ${ni}` : null,
            exploitYield ? `Exploit yield: ${exploitYield}` : null,
            it.dup_ratio >= 0 ? `Dup ratio: ${(it.dup_ratio * 100).toFixed(0)}%` : null,
        ].filter(Boolean).join(' | ');
        return (
            <div
                key={it.iteration}
                className="iter-cell"
                title={tip}
                style={{
                    width: '40px', height: '48px',
                    background: color,
                    borderRadius: '4px',
                    display: 'flex', flexDirection: 'column',
                    alignItems: 'center', justifyContent: 'space-between',
                    padding: '5px 0',
                    cursor: 'default',
                }}
            >
                <span style={{ fontSize: '11px', fontWeight: 700, color: 'rgba(0,0,0,0.8)', lineHeight: 1 }}>
                    {it.iteration}
                </span>
                <span style={{ fontSize: '9px', fontWeight: 700, color: 'rgba(0,0,0,0.65)', lineHeight: 1 }}>
                    {MODE_LABELS[mode] || mode.slice(0, 3)}
                </span>
            </div>
        );
    };

    return (
        <div style={analyticsPanelStyle}>
            <div style={{ ...analyticsTitleStyle, flexWrap: 'wrap', gap: 8 }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}><Target size={16} /> Strategy Timeline</span>
                <div style={{ display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap' }}>
                    <span style={{ ...analyticsStatStyle, color: MODE_COLORS[dominant] || 'rgba(255,255,255,0.65)' }}>
                        Dominant: {dominant}
                    </span>
                    <span style={{ ...analyticsStatStyle, color: exploitPct > 50 ? 'var(--error)' : exploitPct > 30 ? 'var(--warning)' : 'rgba(255,255,255,0.65)' }}>
                        Exploit: {exploitPct}%
                    </span>
                    {useCompact && (
                        <button
                            onClick={toggleAll}
                            style={{
                                background: 'rgba(255,255,255,0.1)',
                                border: '1px solid rgba(255,255,255,0.2)',
                                borderRadius: '4px',
                                color: 'rgba(255,255,255,0.7)',
                                fontSize: '10px',
                                padding: '2px 8px',
                                cursor: 'pointer',
                            }}
                        >
                            {allExpanded ? 'Collapse' : 'Expand All'}
                        </button>
                    )}
                </div>
            </div>

            {/* Iteration blocks or individual cells */}
            <div style={{ display: 'flex', gap: '2px', flexWrap: 'wrap', marginBottom: '8px' }}>
                {useCompact && !allExpanded ? (
                    blocks.map((block, idx) => {
                        const isExpanded = expandedBlocks[idx];
                        const color = MODE_COLORS[block.mode] || '#6b7280';
                        const label = MODE_LABELS[block.mode] || block.mode.slice(0, 3);
                        const count = block.iterations.length;

                        if (isExpanded) {
                            return (
                                <div key={idx} style={{ display: 'contents' }}>
                                    {block.iterations.map(it => renderCell(it))}
                                    <div
                                        onClick={() => toggleBlock(idx)}
                                        title="Collapse block"
                                        style={{
                                            width: '20px', height: '48px',
                                            background: 'rgba(255,255,255,0.1)',
                                            borderRadius: '3px',
                                            display: 'flex', alignItems: 'center', justifyContent: 'center',
                                            cursor: 'pointer',
                                            fontSize: '10px',
                                            color: 'rgba(255,255,255,0.5)',
                                        }}
                                    >
                                        ‹
                                    </div>
                                </div>
                            );
                        }

                        // Single-iteration blocks render as normal cells
                        if (count === 1) return renderCell(block.iterations[0]);

                        // Collapsed block
                        const avgPoolMax = block.iterations.reduce((s, it) => s + (it.pool_max || 0), 0) / count;
                        const totalMols = totalFromIterations(block.iterations, 'mol_generated');
                        const tip = [
                            `${block.mode} (iter ${block.start}-${block.end})`,
                            `${count} iterations`,
                            `Avg pool_max: ${avgPoolMax.toFixed(4)}`,
                            `Total mols: ${totalMols}`,
                        ].join('\n');

                        // Width: min 40px, scale with count, max 200px
                        const width = Math.min(220, Math.max(56, 40 + count * 2));

                        return (
                            <div
                                key={idx}
                                className="iter-cell"
                                title={tip}
                                onClick={() => toggleBlock(idx)}
                                style={{
                                    width: `${width}px`, height: '48px',
                                    background: color,
                                    borderRadius: '4px',
                                    display: 'flex', flexDirection: 'column',
                                    alignItems: 'center', justifyContent: 'center',
                                    padding: '4px 8px',
                                    cursor: 'pointer',
                                    gap: '2px',
                                }}
                            >
                                <span style={{ fontSize: '11px', fontWeight: 700, color: 'rgba(0,0,0,0.8)', lineHeight: 1 }}>
                                    {label} {block.start === block.end ? block.start : `${block.start}-${block.end}`}
                                </span>
                                <span style={{ fontSize: '9px', fontWeight: 600, color: 'rgba(0,0,0,0.55)', lineHeight: 1 }}>
                                    {count} iters
                                </span>
                            </div>
                        );
                    })
                ) : (
                    iterations.map(it => renderCell(it))
                )}
            </div>

            {/* Legend */}
            <div style={{ display: 'flex', gap: '12px', flexWrap: 'wrap', fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>
                {Object.entries(MODE_COLORS).map(([mode, color]) => (
                    <span key={mode} style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                        <span style={{ width: '10px', height: '10px', background: color, borderRadius: '2px', display: 'inline-block' }} />
                        {mode}
                    </span>
                ))}
            </div>
        </div>
    );
}

