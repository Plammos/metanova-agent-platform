import { useMemo } from 'react';
import { analyticsPanelStyle, analyticsStatStyle } from './analyticsStyles';
import { FP_THRESHOLDS } from '../../utils/fingerprint';
import { Lightbulb } from 'lucide-react';

const HEALTH_COLORS = { good: '#3fb950', warn: '#d29922', critical: '#f85149' };

const healthDotStyle = (color) => ({
    width: 10, height: 10, borderRadius: '50%',
    background: color, display: 'inline-block', flexShrink: 0,
    boxShadow: `0 0 6px ${color}50`,
});

export default function FingerprintHealthCard({ iterations }) {
    // Single-pass aggregation over iterations
    const metrics = useMemo(() => {
        if (!iterations || iterations.length < 2) return null;
        const hasData = iterations.some(it =>
            (it.exploit_composite_avg != null && it.exploit_composite_avg !== 0) ||
            (it.exploit_morgan_avg != null && it.exploit_morgan_avg !== 0) ||
            (it.exploit_fcfp_avg != null && it.exploit_fcfp_avg !== 0) ||
            (it.synthon_sim != null && it.synthon_sim !== 0)
        );
        if (!hasData) return null;
        let compositeSum = 0, compositeN = 0;
        let morganSum = 0, morganN = 0;
        let fcfpSum = 0, fcfpN = 0;
        let synthonSum = 0, synthonN = 0;
        let stage1Total = 0, stage1MolTotal = 0;

        for (const it of iterations) {
            if (it.exploit_composite_avg != null) {
                compositeSum += it.exploit_composite_avg; compositeN++;
            }
            if (it.exploit_morgan_avg != null) {
                morganSum += it.exploit_morgan_avg; morganN++;
            }
            if (it.exploit_fcfp_avg != null) {
                fcfpSum += it.exploit_fcfp_avg; fcfpN++;
            }
            if (it.synthon_sim != null) {
                synthonSum += it.synthon_sim; synthonN++;
            }
            if (it.exploit_stage1_count != null && it.mol_generated > 0) {
                stage1Total += it.exploit_stage1_count;
                stage1MolTotal += it.mol_generated;
            }
        }
        return { compositeSum, compositeN, morganSum, morganN, fcfpSum, fcfpN, synthonSum, synthonN, stage1Total, stage1MolTotal };
    }, [iterations]);

    if (!metrics) return null;

    // 1. Composite indicator
    const avgComposite = metrics.compositeN > 0 ? metrics.compositeSum / metrics.compositeN : 0;
    const compositeHealth = avgComposite > FP_THRESHOLDS.composite.good
        ? { icon: 'good', label: avgComposite.toFixed(2), tip: 'Pipeline de exploit eficiente' }
        : avgComposite > FP_THRESHOLDS.composite.warn
            ? { icon: 'warn', label: avgComposite.toFixed(2), tip: 'Composite moderado \u2014 revisar thresholds' }
            : { icon: 'critical', label: avgComposite.toFixed(2), tip: 'Candidatos pouco similares \u2014 considere relaxar thresholds' };

    // 2. Morgan vs FCFP balance
    let balanceHealth = { icon: 'good', label: '\u2014', tip: 'Sem dados de Morgan/FCFP' };
    if (metrics.morganN > 0 && metrics.fcfpN > 0) {
        const avgMorgan = metrics.morganSum / metrics.morganN;
        const avgFcfp = metrics.fcfpSum / metrics.fcfpN;
        const total = avgMorgan + avgFcfp;
        const morganPct = total > 0 ? Math.round((avgMorgan / total) * 100) : 50;
        const fcfpPct = 100 - morganPct;
        const label = `${morganPct}/${fcfpPct}%`;
        if (morganPct >= FP_THRESHOLDS.balance.good_min && morganPct <= FP_THRESHOLDS.balance.good_max) {
            balanceHealth = { icon: 'good', label, tip: 'Balanceado' };
        } else if (morganPct > FP_THRESHOLDS.balance.warn || morganPct < (100 - FP_THRESHOLDS.balance.warn)) {
            balanceHealth = { icon: 'warn', label, tip: morganPct > FP_THRESHOLDS.balance.warn ? 'Morgan dominando \u2014 FCFP pode melhorar em rxn:5' : 'FCFP dominando \u2014 verificar pesos' };
        } else {
            balanceHealth = { icon: 'warn', label, tip: 'Ligeiramente desbalanceado' };
        }
    }

    // 3. Synthon Focus
    let synthonHealth = { icon: 'good', label: '\u2014', tip: 'Sem dados de synthon' };
    if (metrics.synthonN > 0) {
        const avgSynthon = metrics.synthonSum / metrics.synthonN;
        if (avgSynthon > FP_THRESHOLDS.synthon.danger) {
            synthonHealth = { icon: 'critical', label: avgSynthon.toFixed(2), tip: 'Muito convergido \u2014 risco de perda de diversidade' };
        } else if (avgSynthon > FP_THRESHOLDS.synthon.warn_high || avgSynthon < FP_THRESHOLDS.synthon.warn_low) {
            synthonHealth = { icon: 'warn', label: avgSynthon.toFixed(2), tip: avgSynthon > FP_THRESHOLDS.synthon.warn_high ? 'Convergindo r\u00E1pido \u2014 monitorar diversidade' : 'Explora\u00E7\u00E3o muito ampla \u2014 focalize' };
        } else {
            synthonHealth = { icon: 'good', label: avgSynthon.toFixed(2), tip: 'Explorando bem' };
        }
    }

    // 4. Stage1 Pass Rate — ratio of totals (not average of ratios)
    let stage1Health = { icon: 'good', label: '\u2014', tip: 'Sem dados de stage1' };
    if (metrics.stage1MolTotal > 0) {
        const avgRate = (metrics.stage1Total / metrics.stage1MolTotal) * 100;
        if (avgRate >= FP_THRESHOLDS.stage1.good_min && avgRate <= FP_THRESHOLDS.stage1.good_max) {
            stage1Health = { icon: 'good', label: `${avgRate.toFixed(0)}%`, tip: 'Filtragem eficiente' };
        } else if ((avgRate >= FP_THRESHOLDS.stage1.warn_min && avgRate < FP_THRESHOLDS.stage1.good_min) || avgRate > FP_THRESHOLDS.stage1.warn_max) {
            stage1Health = { icon: 'warn', label: `${avgRate.toFixed(0)}%`, tip: avgRate < FP_THRESHOLDS.stage1.good_min ? 'Threshold agressivo \u2014 considere baixar para 0.35' : 'Threshold frouxo \u2014 candidatos pouco filtrados' };
        } else {
            stage1Health = { icon: 'critical', label: `${avgRate.toFixed(0)}%`, tip: 'Taxa de passagem muito baixa \u2014 revisar threshold' };
        }
    }

    const items = [
        { ...compositeHealth, name: 'Composite' },
        { ...balanceHealth, name: 'Morgan/FCFP' },
        { ...synthonHealth, name: 'Synthon' },
        { ...stage1Health, name: 'Stage1' },
    ];

    const topIssue = items.find(i => i.icon === 'critical') || items.find(i => i.icon === 'warn');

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
                    <div style={{ marginLeft: 'auto', fontSize: '11px', color: topIssue.icon === 'critical' ? 'var(--error)' : 'var(--warning)', fontStyle: 'italic', maxWidth: '300px', display: 'flex', alignItems: 'center', gap: 4 }}>
                        <Lightbulb size={12} style={{ flexShrink: 0 }} />
                        {topIssue.tip}
                    </div>
                )}
            </div>
        </div>
    );
}
