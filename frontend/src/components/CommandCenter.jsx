import { useState, useEffect, useRef } from 'react';
import { Radio } from 'lucide-react';

export function AnimatedCounter({ value, duration = 800, decimals = 0, prefix = '', suffix = '', className = '' }) {
    const [display, setDisplay] = useState(0);
    const prevValue = useRef(0);
    const frameRef = useRef(null);

    useEffect(() => {
        const numValue = typeof value === 'number' ? value : parseFloat(value) || 0;
        const startValue = prevValue.current;
        const diff = numValue - startValue;
        const startTime = performance.now();

        const animate = (now) => {
            const elapsed = now - startTime;
            const progress = Math.min(elapsed / duration, 1);
            const eased = 1 - Math.pow(1 - progress, 3);
            const current = startValue + diff * eased;

            setDisplay(current);

            if (progress < 1) {
                frameRef.current = requestAnimationFrame(animate);
            } else {
                prevValue.current = numValue;
            }
        };

        frameRef.current = requestAnimationFrame(animate);
        return () => cancelAnimationFrame(frameRef.current);
    }, [value, duration]);

    const formatted = decimals > 0
        ? display.toFixed(decimals)
        : Math.round(display).toLocaleString();

    return (
        <span className={`stat-value-animated ${className}`}>
            {prefix}{formatted}{suffix}
        </span>
    );
}

export function LiveIndicator({ label = 'Live' }) {
    return (
        <span className="live-indicator">
            <span className="live-indicator-dot" />
            {label}
        </span>
    );
}

export function ActivityFeed({ items = [] }) {
    if (items.length === 0) {
        return (
            <div className="empty-state" style={{ padding: 'var(--space-6)' }}>
                <div className="empty-state-icon">
                    <Radio size={28} />
                </div>
                <div className="empty-state-text">No recent activity</div>
            </div>
        );
    }

    return (
        <div className="activity-feed">
            {items.map((item, i) => (
                <div className={`activity-item ${item.type || ''}`} key={item.id || i}>
                    <span className="activity-dot" />
                    <span className="activity-text">{item.text}</span>
                    <span className="activity-time">{item.time}</span>
                </div>
            ))}
        </div>
    );
}
