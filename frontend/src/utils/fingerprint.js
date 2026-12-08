export const FP_THRESHOLDS = {
    composite: { good: 0.45, warn: 0.30 },
    synthon: { danger: 0.90, warn_high: 0.80, warn_low: 0.40 },
    balance: { good_min: 35, good_max: 65, warn: 70 },
    stage1: { good_min: 10, good_max: 30, warn_min: 5, warn_max: 40 },
};

export function compositeColor(val) {
    if (val == null) return 'rgba(255,255,255,0.2)';
    if (val > FP_THRESHOLDS.composite.good) return '#22c55e';
    if (val > FP_THRESHOLDS.composite.warn) return '#eab308';
    return '#ef4444';
}
