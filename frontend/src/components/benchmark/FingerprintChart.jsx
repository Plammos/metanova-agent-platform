import { useMemo } from 'react';
import {
    ResponsiveContainer, ComposedChart, Area, Line, XAxis, YAxis,
    CartesianGrid, Tooltip, ReferenceArea,
} from 'recharts';
import { analyticsPanelStyle, analyticsTitleStyle, analyticsStatStyle } from './analyticsStyles';
import { CHART_COLORS } from '../../constants/chartColors';

function FPTooltip({ active, payload }) {
    if (!active || !payload?.length) return null;
    const d = payload[0]?.payload;
    if (!d) return null;

    const morgan = d.exploit_morgan_avg;
    const fcfp = d.exploit_fcfp_avg;
    const total = (morgan ?? 0) + (fcfp ?? 0);
    const morganPct = total > 0 ? Math.round((morgan / total) * 100) : null;

    return (
        <div style={{
            background: 'rgba(10,15,28,0.95)',
            border: '1px solid rgba(249,115,22,0.2)',
            borderRadius: '8px',
            padding: '10px 14px',
            minWidth: '200px',
            backdropFilter: 'blur(8px)',
        }}>
            <div style={{ fontWeight: 600, marginBottom: 6, fontSize: 12, color: '#fff' }}>
                Iteration {d.iteration} {d.mode ? `(${d.mode})` : ''}
            </div>
            {d.synthon_sim != null && (
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3, fontSize: 12 }}>
                    <span style={{ color: 'rgba(255,255,255,0.7)' }}>Synthon Sim</span>
                    <span style={{ color: '#9ca3af', fontFamily: 'var(--font-mono)' }}>{d.synthon_sim.toFixed(3)}</span>
                </div>
            )}
            {d.exploit_composite_avg != null && (
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3, fontSize: 12 }}>
                    <span style={{ color: 'rgba(255,255,255,0.7)' }}>Composite</span>
                    <span style={{ color: CHART_COLORS.green, fontWeight: 600, fontFamily: 'var(--font-mono)' }}>{d.exploit_composite_avg.toFixed(3)}</span>
                </div>
            )}
            {morgan != null && (
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3, fontSize: 12 }}>
                    <span style={{ color: 'rgba(255,255,255,0.7)' }}>Morgan</span>
                    <span style={{ color: CHART_COLORS.orange, fontFamily: 'var(--font-mono)' }}>
                        {morgan.toFixed(3)}{morganPct != null && ` (${morganPct}%)`}
                    </span>
                </div>
            )}
            {fcfp != null && (
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3, fontSize: 12 }}>
                    <span style={{ color: 'rgba(255,255,255,0.7)' }}>FCFP</span>
                    <span style={{ color: '#60a5fa', fontFamily: 'var(--font-mono)' }}>
                        {fcfp.toFixed(3)}{morganPct != null && ` (${100 - morganPct}%)`}
                    </span>
                </div>
            )}
            {d.fp_extra && Object.keys(d.fp_extra).length > 0 && (
                <div style={{ borderTop: '1px solid rgba(255,255,255,0.1)', paddingTop: 4, marginTop: 4 }}>
                    <div style={{ fontSize: 10, color: 'rgba(255,255,255,0.5)', marginBottom: 2 }}>Extra</div>
                    {Object.entries(d.fp_extra).map(([k, val]) => (
                        <div key={k} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11 }}>
                            <span style={{ color: 'rgba(255,255,255,0.6)' }}>{k}</span>
                            <span style={{ color: 'rgba(255,255,255,0.8)', fontFamily: 'var(--font-mono)' }}>{typeof val === 'number' ? val.toFixed(val < 1 ? 3 : 0) : val}</span>
                        </div>
                    ))}
                </div>
            )}
        </div>
    );
}

export default function FingerprintChart({ iterations }) {
    const { chartData, synthonRanges, exploitRanges, compositeVals, avgComposite, trend, minY, maxY } = useMemo(() => {
        if (!iterations || iterations.length < 2) return { chartData: [], synthonRanges: [], exploitRanges: [], compositeVals: [], avgComposite: 0, trend: '—', minY: 0, maxY: 1 };

        const hasData = iterations.some(it =>
            (it.synthon_sim != null && it.synthon_sim !== 0) ||
            (it.exploit_composite_avg != null && it.exploit_composite_avg !== 0) ||
            (it.exploit_morgan_avg != null && it.exploit_morgan_avg !== 0) ||
            (it.exploit_fcfp_avg != null && it.exploit_fcfp_avg !== 0)
        );
        if (!hasData) return { chartData: [], synthonRanges: [], exploitRanges: [], compositeVals: [], avgComposite: 0, trend: '—', minY: 0, maxY: 1 };
        // Build chart data
        const cd = iterations.map(it => ({
            iteration: it.iteration,
            mode: it.mode || '',
            synthon_sim: it.synthon_sim ?? null,
            exploit_composite_avg: it.exploit_composite_avg ?? null,
            exploit_morgan_avg: it.exploit_morgan_avg ?? null,
            exploit_fcfp_avg: it.exploit_fcfp_avg ?? null,
            fp_extra: typeof it.fp_extra === 'string' ? JSON.parse(it.fp_extra) : (it.fp_extra || null),
        }));

        // Compute phase boundaries for ReferenceArea
        const synRanges = [];
        const expRanges = [];
        let currentRange = null;
        let currentType = null;

        cd.forEach((d, i) => {
            const type = d.mode?.startsWith('SYNTHON') ? 'synthon'
                : (d.mode === 'EXPLOIT' ? 'exploit'
                : (d.mode === 'FILTER' ? 'synthon'
                : (d.mode === 'SURROGATE' ? 'exploit' : null)));
            if (type !== currentType) {
                if (currentRange) {
                    currentRange.x2 = cd[i - 1].iteration;
                    (currentType === 'synthon' ? synRanges : expRanges).push(currentRange);
                }
                currentRange = type ? { x1: d.iteration, x2: d.iteration } : null;
                currentType = type;
            }
        });
        if (currentRange && currentType) {
            currentRange.x2 = cd[cd.length - 1].iteration;
            (currentType === 'synthon' ? synRanges : expRanges).push(currentRange);
        }

        // Stats
        const cVals = cd.filter(d => d.exploit_composite_avg != null).map(d => d.exploit_composite_avg);
        const avg = cVals.length > 0 ? cVals.reduce((a, b) => a + b, 0) / cVals.length : 0;
        const t = cVals.length >= 3
            ? (cVals[cVals.length - 1] > cVals[0] + 0.02 ? '\u2191' : cVals[cVals.length - 1] < cVals[0] - 0.02 ? '\u2193' : '\u2192')
            : '\u2192';

        // Y domain
        const allVals = cd.flatMap(d => [d.synthon_sim, d.exploit_composite_avg, d.exploit_morgan_avg, d.exploit_fcfp_avg].filter(v => v != null));
        const mn = allVals.length > 0 ? Math.max(0, Math.min(...allVals) - 0.05) : 0;
        const mx = allVals.length > 0 ? Math.min(1, Math.max(...allVals) + 0.05) : 1;

        return { chartData: cd, synthonRanges: synRanges, exploitRanges: expRanges, compositeVals: cVals, avgComposite: avg, trend: t, minY: mn, maxY: mx };
    }, [iterations]);

    if (!chartData.length) return null;

    // Smart tick interval for large datasets
    const fpCount = chartData.length;
    const tickInterval = fpCount <= 30 ? 0 : fpCount <= 80 ? Math.round(fpCount / 20) : fpCount <= 200 ? Math.round(fpCount / 15) : Math.round(fpCount / 12);
    const hideDots = fpCount > 80;

    return (
        <div style={analyticsPanelStyle}>
            <div style={{ ...analyticsTitleStyle, flexWrap: 'wrap', gap: 8 }}>
                <span>Fingerprint Similarity</span>
                <div style={{ display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap' }}>
                    {compositeVals.length > 0 && (
                        <span style={{ ...analyticsStatStyle, color: CHART_COLORS.green }}>
                            Composite: {avgComposite.toFixed(2)} {trend}
                        </span>
                    )}
                </div>
            </div>
            <ResponsiveContainer width="100%" height={200}>
                <ComposedChart data={chartData} margin={{ top: 10, right: 20, left: 10, bottom: 5 }}>
                    <defs>
                        <linearGradient id="fpCompositeGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor={CHART_COLORS.green} stopOpacity={0.3} />
                            <stop offset="95%" stopColor={CHART_COLORS.green} stopOpacity={0.02} />
                        </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
                    <XAxis dataKey="iteration" tick={{ fill: 'rgba(255,255,255,0.6)', fontSize: 10 }} axisLine={{ stroke: 'rgba(255,255,255,0.08)' }} tickLine={false} interval={tickInterval} />
                    <YAxis domain={[minY, maxY]} tick={{ fill: 'rgba(255,255,255,0.6)', fontSize: 10, fontFamily: 'var(--font-mono)' }} axisLine={false} tickLine={false} width={40} tickFormatter={v => v.toFixed(2)} />
                    <Tooltip content={<FPTooltip />} cursor={{ stroke: 'rgba(255,255,255,0.1)' }} />

                    {/* Phase backgrounds — only label ranges wide enough to avoid overlap */}
                    {synthonRanges.map((r, i) => {
                        const span = r.x2 - r.x1;
                        const showLabel = span >= fpCount * 0.05;
                        return (
                            <ReferenceArea
                                key={`syn-${i}`}
                                x1={r.x1}
                                x2={r.x2}
                                fill="rgba(156,163,175,0.10)"
                                stroke="rgba(156,163,175,0.25)"
                                strokeDasharray="4 2"
                                {...(showLabel ? { label: { value: 'SYNTHON', position: 'insideTopLeft', fill: 'rgba(156,163,175,0.50)', fontSize: 9, fontWeight: 600, offset: 6 } } : {})}
                            />
                        );
                    })}
                    {exploitRanges.map((r, i) => {
                        const span = r.x2 - r.x1;
                        const showLabel = span >= fpCount * 0.05;
                        return (
                            <ReferenceArea
                                key={`exp-${i}`}
                                x1={r.x1}
                                x2={r.x2}
                                fill="rgba(249,115,22,0.10)"
                                stroke="rgba(249,115,22,0.30)"
                                strokeDasharray="4 2"
                                {...(showLabel ? { label: { value: 'EXPLOIT', position: 'insideTopLeft', fill: 'rgba(249,115,22,0.60)', fontSize: 9, fontWeight: 600, offset: 6 } } : {})}
                            />
                        );
                    })}

                    {/* Synthon sim — dotted grey, all iters */}
                    <Line type="monotone" dataKey="synthon_sim" stroke="#9ca3af" strokeWidth={1.5} strokeDasharray="4 3" dot={hideDots ? false : { r: 2, fill: '#9ca3af' }} connectNulls={false} name="Synthon" />

                    {/* Composite — area fill, KPI */}
                    <Area type="monotone" dataKey="exploit_composite_avg" stroke={CHART_COLORS.green} strokeWidth={2} fill="url(#fpCompositeGrad)" dot={hideDots ? false : { r: 3, fill: '#0a0f1c', stroke: CHART_COLORS.green, strokeWidth: 2 }} connectNulls={false} name="Composite" />

                    {/* Morgan — thin orange */}
                    <Line type="monotone" dataKey="exploit_morgan_avg" stroke={CHART_COLORS.orange} strokeWidth={1.5} dot={hideDots ? false : { r: 2, fill: CHART_COLORS.orange }} connectNulls={false} name="Morgan" />

                    {/* FCFP — thin blue */}
                    <Line type="monotone" dataKey="exploit_fcfp_avg" stroke="#60a5fa" strokeWidth={1.5} dot={hideDots ? false : { r: 2, fill: '#60a5fa' }} connectNulls={false} name="FCFP" />
                </ComposedChart>
            </ResponsiveContainer>

            {/* Legend */}
            <div style={{ display: 'flex', gap: '16px', justifyContent: 'center', marginTop: '4px', fontSize: '10px', color: 'rgba(255,255,255,0.6)', flexWrap: 'wrap' }}>
                <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                    <span style={{ display: 'inline-block', width: 10, height: 2, background: '#9ca3af', borderRadius: 2 }} /> Synthon
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                    <span style={{ display: 'inline-block', width: 10, height: 8, background: 'rgba(34,197,94,0.2)', borderRadius: 1 }} /> Composite
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                    <span style={{ display: 'inline-block', width: 10, height: 2, background: CHART_COLORS.orange, borderRadius: 2 }} /> Morgan
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                    <span style={{ display: 'inline-block', width: 10, height: 2, background: '#60a5fa', borderRadius: 2 }} /> FCFP
                </span>
                {synthonRanges.length > 0 && (
                    <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                        <span style={{ display: 'inline-block', width: 10, height: 8, background: 'rgba(156,163,175,0.18)', border: '1px dashed rgba(156,163,175,0.35)', borderRadius: 1 }} /> Synthon Phase
                    </span>
                )}
                {exploitRanges.length > 0 && (
                    <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                        <span style={{ display: 'inline-block', width: 10, height: 8, background: 'rgba(249,115,22,0.18)', border: '1px dashed rgba(249,115,22,0.40)', borderRadius: 1 }} /> Exploit Phase
                    </span>
                )}
            </div>
        </div>
    );
}
