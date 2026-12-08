import { useMemo } from 'react';
import {
    ResponsiveContainer, ComposedChart, Line, XAxis, YAxis,
    CartesianGrid, Tooltip, ReferenceLine,
} from 'recharts';
import { analyticsPanelStyle, analyticsTitleStyle, analyticsStatStyle } from './analyticsStyles';
import { CHART_COLORS } from '../../constants/chartColors';

// ── Known field registry ─────────────────────────────────
// Known fields get nice labels and stable colors.
// Unknown fields auto-detected from fp_extra / extra_metrics still plot.
const KNOWN_FIELDS = {
    // DPEX_DJA (winner)
    pop_a:           { label: 'Pop A',          color: CHART_COLORS.violet },
    pop_b:           { label: 'Pop B',          color: CHART_COLORS.purple },
    tabu_total:      { label: 'Tabu Size',      color: CHART_COLORS.orange },
    dja_cands:       { label: 'DJA Cands',      color: CHART_COLORS.cyan },
    tabu_cands:      { label: 'Tabu Rejected',  color: CHART_COLORS.red },
    // B03 pipeline
    tversky:         { label: 'Tversky Sim',    color: CHART_COLORS.green },
    consensus:       { label: 'Consensus',      color: '#34d399' },
    faiss_neighbors: { label: 'FAISS Neighbors', color: '#60a5fa' },
    gen_faiss:       { label: 'Gen FAISS',      color: CHART_COLORS.sky },
    gen_crossover:   { label: 'Gen Crossover',  color: CHART_COLORS.purple },
    gen_random:      { label: 'Gen Random',     color: '#fbbf24' },
    // GA / exploit
    exploitability:      { label: 'Exploitability',  color: CHART_COLORS.orange },
    reinforce_intensity: { label: 'Reinforce',       color: CHART_COLORS.red },
    sim_decay_factor:    { label: 'Sim Decay',       color: CHART_COLORS.yellow },
    // Derived
    pool_avg_delta:  { label: 'Pool Avg \u0394', color: '#00ffaa' },
};

const AUTO_COLORS = [
    '#fb923c', '#a3e635', '#2dd4bf', '#c084fc', '#f472b6',
    '#fbbf24', '#34d399', '#818cf8', '#f87171', '#38bdf8',
];

// Fields already visualized in other charts
const SKIP_FIELDS = new Set([
    'iteration', 'mode', 'phase',
    'pool_avg', 'pool_max', 'pool_entropy',
    'mol_generated', 'mol_scored', 'mol_seen_before',
    'gen_time_s', 'score_time_s', 'duration_s', 'total_time_s',
    'dup_ratio', 'dup_percent', 'exploit_yield',
    'no_improvement_counter', 'scaffold_diversity',
    'exploit_composite_avg', 'exploit_morgan_avg', 'exploit_fcfp_avg',
    'synthon_sim', 'exploit_stage1_count', 'surrogate_filtered',
    'mutation_prob', 'elite_frac',
    'pool_max_delta', 'pool_max_flat', 'pool_avg_delta',
    'exploit_reactants', 'created_at',
]);

function getMeta(key, autoIdx) {
    const known = KNOWN_FIELDS[key];
    if (known) return { ...known };
    return {
        label: key.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()),
        color: AUTO_COLORS[autoIdx % AUTO_COLORS.length],
    };
}

function MetricsTooltip({ active, payload, fieldMeta }) {
    if (!active || !payload?.length) return null;
    const d = payload[0]?.payload;
    if (!d) return null;

    // Collect visible fields (dynamic + secondary) from fieldMeta
    const entries = Object.entries(fieldMeta)
        .map(([key, meta]) => ({ key, meta, val: d[key] }))
        .filter(e => e.val != null);

    if (entries.length === 0) return null;

    return (
        <div style={{
            background: 'rgba(10,15,28,0.95)',
            border: '1px solid rgba(99,102,241,0.2)',
            borderRadius: '8px',
            padding: '10px 14px',
            minWidth: '180px',
            backdropFilter: 'blur(8px)',
        }}>
            <div style={{ fontWeight: 600, marginBottom: 6, fontSize: 12, color: '#fff' }}>
                Iteration {d.iteration}
            </div>
            {entries.map(({ key, meta, val }) => {
                const formatted = typeof val === 'number'
                    ? (Number.isInteger(val) ? val : val.toFixed(4))
                    : val;
                return (
                    <div key={key} style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3, fontSize: 12 }}>
                        <span style={{ color: 'rgba(255,255,255,0.7)' }}>{meta.label}</span>
                        <span style={{ color: meta.color, fontFamily: 'var(--font-mono)' }}>{formatted}</span>
                    </div>
                );
            })}
        </div>
    );
}

export default function ExtraMetricsChart({ iterations }) {
    const analysis = useMemo(() => {
        if (!iterations || iterations.length < 2) return { hasData: false };
        // 1. Collect all numeric values per field
        const raw = {};   // key → [values]
        const rows = iterations.map(it => {
            const fp = typeof it.fp_extra === 'string' ? JSON.parse(it.fp_extra) : (it.fp_extra || {});
            const em = typeof it.extra_metrics === 'string' ? JSON.parse(it.extra_metrics) : (it.extra_metrics || {});
            const merged = { ...fp, ...em };
            const row = { iteration: it.iteration };
            for (const [k, v] of Object.entries(merged)) {
                if (SKIP_FIELDS.has(k) || typeof v !== 'number') continue;
                row[k] = v;
                (raw[k] ??= []).push(v);
            }
            return row;
        });

        // 2. Classify each field
        const dynamic = [];     // varying fields → chart lines
        const constants = [];   // near-constant → reference lines
        const secondary = [];   // different scale → right Y axis
        let autoIdx = 0;

        for (const [key, vals] of Object.entries(raw)) {
            const nonZero = vals.filter(v => v !== 0);
            if (nonZero.length === 0) continue; // all zeros, skip

            const mn = Math.min(...vals);
            const mx = Math.max(...vals);
            const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
            const range = mx - mn;

            // Coefficient of variation: low = near-constant
            const cv = avg !== 0 ? (Math.sqrt(vals.reduce((s, v) => s + (v - avg) ** 2, 0) / vals.length) / Math.abs(avg)) : 0;

            const meta = getMeta(key, KNOWN_FIELDS[key] ? 0 : autoIdx++);
            const info = { key, meta, avg, mn, mx, range, count: nonZero.length, total: vals.length };

            if (cv < 0.03 && vals.length > 5) {
                // Near-constant: show as reference line
                constants.push(info);
            } else {
                dynamic.push(info);
            }
        }

        if (dynamic.length === 0 && constants.length === 0) {
            return { hasData: false };
        }

        // 3. Detect scale separation among dynamic fields
        // If a field's max is < 5% of the primary group's max, put it on secondary axis
        const primaryMax = dynamic.reduce((mx, f) => Math.max(mx, f.mx), 0);
        const finalDynamic = [];
        for (const f of dynamic) {
            if (primaryMax > 0 && f.mx < primaryMax * 0.05 && f.mx < 1) {
                f.axis = 'right';
                secondary.push(f);
            } else {
                f.axis = 'left';
                finalDynamic.push(f);
            }
        }

        // 4. Build chart data (null → undefined for Recharts)
        const allFields = [...finalDynamic, ...secondary];
        const chartData = rows.map(row => {
            const clean = { iteration: row.iteration };
            for (const f of allFields) {
                clean[f.key] = row[f.key] ?? undefined;
            }
            return clean;
        });

        // 5. Build merged field meta for tooltip (includes all fields)
        const allMeta = {};
        for (const f of [...allFields, ...constants]) {
            allMeta[f.key] = f.meta;
        }

        return {
            hasData: true,
            chartData,
            dynamic: finalDynamic,
            secondary,
            constants,
            allMeta,
            primaryMax,
            secondaryMax: secondary.reduce((mx, f) => Math.max(mx, f.mx), 0),
        };
    }, [iterations]);

    if (!analysis.hasData) return null;

    const { chartData, dynamic: dynFields, secondary: secFields, constants, allMeta, primaryMax, secondaryMax } = analysis;

    const count = chartData.length;
    const tickInterval = count <= 30 ? 0 : count <= 80 ? Math.round(count / 20) : Math.round(count / 15);
    const hideDots = count > 80;
    const hasSecondary = secFields.length > 0;

    // Header: top 3 dynamic by data count, plus constants
    const headerDynamic = dynFields
        .sort((a, b) => b.count - a.count)
        .slice(0, 2);

    return (
        <div style={analyticsPanelStyle}>
            <div style={{ ...analyticsTitleStyle, flexWrap: 'wrap', gap: 8 }}>
                <span>Operational Metrics</span>
                <div style={{ display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap' }}>
                    {headerDynamic.map(f => (
                        <span key={f.key} style={{ ...analyticsStatStyle, color: f.meta.color }}>
                            {f.meta.label}: {f.avg > 10 ? Math.round(f.avg) : f.avg.toFixed(2)}
                        </span>
                    ))}
                    {constants.map(f => (
                        <span key={f.key} style={{ ...analyticsStatStyle, color: f.meta.color }}>
                            {f.meta.label}: {f.avg > 10 ? Math.round(f.avg) : f.avg.toFixed(2)}
                        </span>
                    ))}
                </div>
            </div>
            <ResponsiveContainer width="100%" height={170}>
                <ComposedChart data={chartData} margin={{ top: 5, right: hasSecondary ? 20 : 10, left: 10, bottom: 5 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
                    <XAxis dataKey="iteration" tick={{ fill: 'rgba(255,255,255,0.6)', fontSize: 10 }} axisLine={{ stroke: 'rgba(255,255,255,0.08)' }} tickLine={false} interval={tickInterval} />
                    <YAxis
                        yAxisId="left"
                        domain={[0, Math.ceil(primaryMax * 1.15) || 1]}
                        allowDataOverflow
                        tick={{ fill: 'rgba(255,255,255,0.6)', fontSize: 10, fontFamily: 'var(--font-mono)' }}
                        axisLine={false} tickLine={false} width={40}
                    />
                    {hasSecondary && (
                        <YAxis
                            yAxisId="right"
                            orientation="right"
                            domain={[0, Math.ceil(secondaryMax * 1.3 * 1000) / 1000 || 1]}
                            allowDataOverflow
                            tick={{ fill: 'rgba(255,255,255,0.4)', fontSize: 9, fontFamily: 'var(--font-mono)' }}
                            axisLine={false} tickLine={false} width={50}
                            tickFormatter={v => v < 1 ? v.toFixed(3) : v.toFixed(1)}
                        />
                    )}
                    <Tooltip content={<MetricsTooltip fieldMeta={allMeta} />} cursor={{ stroke: 'rgba(255,255,255,0.1)' }} />

                    {/* Constant fields as horizontal reference lines */}
                    {constants.map(f => (
                        <ReferenceLine
                            key={f.key}
                            yAxisId="left"
                            y={Math.round(f.avg)}
                            stroke={f.meta.color}
                            strokeDasharray="6 3"
                            strokeOpacity={0.5}
                            label={{
                                value: `${f.meta.label}: ${f.avg > 10 ? Math.round(f.avg) : f.avg.toFixed(2)}`,
                                position: 'insideTopRight',
                                fill: f.meta.color,
                                fontSize: 9,
                                fontWeight: 600,
                                opacity: 0.7,
                            }}
                        />
                    ))}

                    {/* Dynamic fields as lines (primary axis) */}
                    {dynFields.map(f => (
                        <Line
                            key={f.key}
                            yAxisId="left"
                            type="monotone"
                            dataKey={f.key}
                            stroke={f.meta.color}
                            strokeWidth={1.8}
                            dot={hideDots ? false : { r: 1.5, fill: f.meta.color }}
                            connectNulls={false}
                            name={f.meta.label}
                        />
                    ))}

                    {/* Secondary axis fields (different scale) */}
                    {secFields.map(f => (
                        <Line
                            key={f.key}
                            yAxisId="right"
                            type="monotone"
                            dataKey={f.key}
                            stroke={f.meta.color}
                            strokeWidth={1.5}
                            strokeDasharray="2 2"
                            dot={false}
                            connectNulls={false}
                            name={f.meta.label}
                        />
                    ))}
                </ComposedChart>
            </ResponsiveContainer>

            {/* Legend */}
            <div style={{ display: 'flex', gap: '14px', justifyContent: 'center', marginTop: '4px', fontSize: '10px', color: 'rgba(255,255,255,0.6)', flexWrap: 'wrap' }}>
                {dynFields.map(f => (
                    <span key={f.key} style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                        <span style={{ display: 'inline-block', width: 10, height: 2, background: f.meta.color, borderRadius: 2 }} />
                        {f.meta.label}
                    </span>
                ))}
                {secFields.map(f => (
                    <span key={f.key} style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                        <span style={{ display: 'inline-block', width: 10, height: 2, background: f.meta.color, borderRadius: 2, borderTop: `1px dashed ${f.meta.color}` }} />
                        {f.meta.label} (right)
                    </span>
                ))}
                {constants.map(f => (
                    <span key={f.key} style={{ display: 'flex', alignItems: 'center', gap: 4, opacity: 0.6 }}>
                        <span style={{ display: 'inline-block', width: 10, height: 0, borderTop: `2px dashed ${f.meta.color}`, borderRadius: 2 }} />
                        {f.meta.label} (fixed)
                    </span>
                ))}
            </div>
        </div>
    );
}
