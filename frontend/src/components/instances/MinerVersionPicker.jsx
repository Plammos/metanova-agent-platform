import { useState, useRef, useEffect, useMemo } from 'react';

/**
 * Extracts the series prefix from a miner name (e.g. "x44" -> "x", "hydra3" -> "hydra", "c83" -> "c").
 */
function getSeries(name) {
    const match = name.match(/^([a-zA-Z]+)/);
    return match ? match[1].toLowerCase() : '?';
}

/**
 * Searchable miner version picker with grouping by status and series filter pills.
 * Props:
 *   - miners: array of miner objects
 *   - value: selected miner id (string)
 *   - onChange: callback(id: string)
 *   - disabled: boolean (optional)
 */
export default function MinerVersionPicker({ miners, value, onChange, disabled }) {
    const [open, setOpen] = useState(false);
    const [search, setSearch] = useState('');
    const [seriesFilter, setSeriesFilter] = useState(null); // null = all
    const containerRef = useRef(null);
    const inputRef = useRef(null);

    const selected = miners.find(m => String(m.id) === value);
    const selectedLabel = selected
        ? (selected.name || selected.version_name || `v${selected.id}`)
        : '';

    // Discover available series from full miner list
    const seriesList = useMemo(() => {
        const counts = {};
        for (const m of miners) {
            const name = (m.name || m.version_name || `v${m.id}`).toLowerCase();
            const s = getSeries(name);
            counts[s] = (counts[s] || 0) + 1;
        }
        // Sort: most items first, but "v" (baseline) last
        return Object.entries(counts)
            .sort((a, b) => b[1] - a[1])
            .map(([s]) => s);
    }, [miners]);

    // Group and filter miners
    const { grouped, totalVisible } = useMemo(() => {
        const q = search.toLowerCase().trim();

        const filtered = miners.filter(m => {
            const name = (m.name || m.version_name || `v${m.id}`).toLowerCase();
            const status = (m.status || '').toLowerCase();
            // Series filter
            if (seriesFilter && getSeries(name) !== seriesFilter) return false;
            // Text search
            if (q && !name.includes(q) && !status.includes(q)) return false;
            return true;
        });

        const statusOrder = ['candidate', 'baseline', 'retired'];
        const groups = {};
        for (const m of filtered) {
            const s = m.status || 'unknown';
            if (!groups[s]) groups[s] = [];
            groups[s].push(m);
        }

        const sorted = statusOrder
            .filter(s => groups[s]?.length)
            .map(s => ({ status: s, items: groups[s] }));

        for (const s of Object.keys(groups)) {
            if (!statusOrder.includes(s)) {
                sorted.push({ status: s, items: groups[s] });
            }
        }

        return {
            grouped: sorted,
            totalVisible: filtered.length,
        };
    }, [miners, search, seriesFilter]);

    // Close on outside click
    useEffect(() => {
        if (!open) return;
        const handler = (e) => {
            if (containerRef.current && !containerRef.current.contains(e.target)) {
                setOpen(false);
                setSearch('');
            }
        };
        document.addEventListener('mousedown', handler);
        return () => document.removeEventListener('mousedown', handler);
    }, [open]);

    // Focus search input when opening
    useEffect(() => {
        if (open && inputRef.current) {
            inputRef.current.focus();
        }
    }, [open]);

    const handleKeyDown = (e) => {
        if (e.key === 'Escape') {
            setOpen(false);
            setSearch('');
        }
    };

    const handleSelect = (id) => {
        onChange(String(id));
        setOpen(false);
        setSearch('');
    };

    const statusColors = {
        candidate: 'var(--accent)',
        baseline: 'var(--info)',
        retired: 'var(--text-muted)',
    };

    const statusLabels = {
        candidate: 'Candidates',
        baseline: 'Baseline',
        retired: 'Retired',
    };

    return (
        <div ref={containerRef} style={{ position: 'relative' }}>
            {/* Trigger button */}
            <button
                type="button"
                className="form-input"
                onClick={() => !disabled && setOpen(!open)}
                style={{
                    width: '100%',
                    textAlign: 'left',
                    cursor: disabled ? 'not-allowed' : 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 'var(--space-2)',
                    opacity: disabled ? 0.5 : 1,
                }}
            >
                <span style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                    {selectedLabel || 'Select miner...'}
                    {selected?.status && (
                        <span style={{
                            fontSize: 'var(--text-xs)',
                            color: statusColors[selected.status] || 'var(--text-muted)',
                            opacity: 0.8,
                        }}>
                            ({selected.status})
                        </span>
                    )}
                </span>
                <svg
                    width="12" height="12" viewBox="0 0 12 12"
                    fill="none" stroke="currentColor" strokeWidth="1.5"
                    style={{
                        transform: open ? 'rotate(180deg)' : 'rotate(0deg)',
                        transition: 'transform var(--duration-fast) var(--ease-out)',
                        opacity: 0.5,
                        flexShrink: 0,
                    }}
                >
                    <path d="M2.5 4.5L6 8L9.5 4.5" />
                </svg>
            </button>

            {/* Dropdown */}
            {open && (
                <div
                    style={{
                        position: 'absolute',
                        top: 'calc(100% + 4px)',
                        left: 0,
                        right: 0,
                        minWidth: '300px',
                        background: 'var(--bg-elevated)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 'var(--radius-md)',
                        boxShadow: '0 12px 40px rgb(0 0 0 / 50%)',
                        zIndex: 100,
                        overflow: 'hidden',
                    }}
                    onKeyDown={handleKeyDown}
                >
                    {/* Search input */}
                    <div style={{
                        padding: 'var(--space-2)',
                        borderBottom: '1px solid var(--border)',
                    }}>
                        <input
                            ref={inputRef}
                            type="text"
                            value={search}
                            onChange={(e) => setSearch(e.target.value)}
                            placeholder="Search miners..."
                            className="form-input"
                            style={{
                                width: '100%',
                                fontSize: 'var(--text-sm)',
                                background: 'var(--bg-tertiary)',
                            }}
                        />
                    </div>

                    {/* Series filter pills */}
                    {seriesList.length > 1 && (
                        <div style={{
                            padding: 'var(--space-1) var(--space-2)',
                            borderBottom: '1px solid var(--border)',
                            display: 'flex',
                            gap: '4px',
                            flexWrap: 'wrap',
                        }}>
                            <button
                                type="button"
                                onClick={() => setSeriesFilter(null)}
                                style={{
                                    padding: '2px 8px',
                                    fontSize: 'var(--text-xs)',
                                    fontFamily: 'var(--font-mono)',
                                    fontWeight: 600,
                                    border: '1px solid',
                                    borderColor: !seriesFilter ? 'var(--accent)' : 'var(--border)',
                                    borderRadius: 'var(--radius-sm)',
                                    background: !seriesFilter ? 'var(--accent-subtle)' : 'transparent',
                                    color: !seriesFilter ? 'var(--accent)' : 'var(--text-secondary)',
                                    cursor: 'pointer',
                                    transition: 'all var(--duration-fast) var(--ease-out)',
                                }}
                            >
                                all
                            </button>
                            {seriesList.map(s => (
                                <button
                                    key={s}
                                    type="button"
                                    onClick={() => setSeriesFilter(seriesFilter === s ? null : s)}
                                    style={{
                                        padding: '2px 8px',
                                        fontSize: 'var(--text-xs)',
                                        fontFamily: 'var(--font-mono)',
                                        fontWeight: 600,
                                        border: '1px solid',
                                        borderColor: seriesFilter === s ? 'var(--accent)' : 'var(--border)',
                                        borderRadius: 'var(--radius-sm)',
                                        background: seriesFilter === s ? 'var(--accent-subtle)' : 'transparent',
                                        color: seriesFilter === s ? 'var(--accent)' : 'var(--text-secondary)',
                                        cursor: 'pointer',
                                        transition: 'all var(--duration-fast) var(--ease-out)',
                                    }}
                                >
                                    {s}
                                </button>
                            ))}
                        </div>
                    )}

                    {/* Results */}
                    <div
                        style={{
                            maxHeight: '280px',
                            overflowY: 'auto',
                            overflowX: 'hidden',
                        }}
                    >
                        {totalVisible === 0 && (
                            <div style={{
                                padding: 'var(--space-4)',
                                textAlign: 'center',
                                color: 'var(--text-muted)',
                                fontSize: 'var(--text-sm)',
                            }}>
                                No miners found
                            </div>
                        )}

                        {grouped.map(({ status, items }) => (
                            <div key={status}>
                                {/* Group header */}
                                <div style={{
                                    padding: 'var(--space-2) var(--space-3)',
                                    fontSize: 'var(--text-xs)',
                                    fontWeight: 600,
                                    color: statusColors[status] || 'var(--text-muted)',
                                    textTransform: 'uppercase',
                                    letterSpacing: '0.05em',
                                    background: 'var(--bg-secondary)',
                                    borderBottom: '1px solid var(--border)',
                                    position: 'sticky',
                                    top: 0,
                                    zIndex: 1,
                                    display: 'flex',
                                    justifyContent: 'space-between',
                                    alignItems: 'center',
                                }}>
                                    <span>{statusLabels[status] || status}</span>
                                    <span style={{
                                        fontWeight: 400,
                                        opacity: 0.6,
                                        fontSize: 'var(--text-xs)',
                                    }}>
                                        {items.length}
                                    </span>
                                </div>

                                {/* Items */}
                                {items.map((m) => {
                                    const name = m.name || m.version_name || `v${m.id}`;
                                    const isSelected = String(m.id) === value;
                                    return (
                                        <button
                                            key={m.id}
                                            type="button"
                                            onClick={() => handleSelect(m.id)}
                                            style={{
                                                display: 'block',
                                                width: '100%',
                                                padding: 'var(--space-2) var(--space-3)',
                                                textAlign: 'left',
                                                background: isSelected
                                                    ? 'var(--accent-subtle)'
                                                    : 'transparent',
                                                border: 'none',
                                                borderLeft: isSelected
                                                    ? '2px solid var(--accent)'
                                                    : '2px solid transparent',
                                                color: isSelected
                                                    ? 'var(--accent)'
                                                    : 'var(--text-primary)',
                                                fontFamily: 'var(--font-mono)',
                                                fontSize: 'var(--text-sm)',
                                                cursor: 'pointer',
                                                transition: 'background var(--duration-fast) var(--ease-out)',
                                            }}
                                            onMouseEnter={(e) => {
                                                if (!isSelected) e.currentTarget.style.background = 'var(--accent-subtle)';
                                            }}
                                            onMouseLeave={(e) => {
                                                if (!isSelected) e.currentTarget.style.background = 'transparent';
                                            }}
                                        >
                                            {name}
                                        </button>
                                    );
                                })}
                            </div>
                        ))}
                    </div>
                </div>
            )}
        </div>
    );
}
