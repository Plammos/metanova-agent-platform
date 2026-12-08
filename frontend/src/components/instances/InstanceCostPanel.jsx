import { StatusBadge } from '../Shared';

function formatRuntime(hours) {
    if (!hours || hours <= 0) return '—';
    const h = Math.floor(hours);
    const m = Math.round((hours - h) * 60);
    if (h === 0) return `${m}m`;
    return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

function formatCost(value) {
    if (value == null) return '—';
    return `$${value.toFixed(2)}`;
}

function BalanceCard({ label, balance, hourlyBurn, borderColor }) {
    const isLow = balance != null && balance < 5;
    const isNegative = balance != null && balance < 0;
    const color = isNegative
        ? 'var(--danger)'
        : isLow
            ? 'var(--accent-yellow, #f0a030)'
            : 'var(--success, #10b981)';

    return (
        <div style={{
            flex: 1,
            padding: 'var(--space-3) var(--space-4)',
            background: 'var(--bg-secondary)',
            borderRadius: 'var(--radius)',
            borderLeft: `3px solid ${borderColor || color}`,
        }}>
            <div style={{
                fontSize: 'var(--text-xs)',
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                color: 'var(--text-tertiary)',
                marginBottom: 2,
            }}>
                {label}
            </div>
            {balance != null ? (
                <div style={{ display: 'flex', alignItems: 'baseline', gap: 'var(--space-3)' }}>
                    <span className="mono" style={{ fontSize: '1.5rem', fontWeight: 700, color }}>
                        {formatCost(balance)}
                    </span>
                    {hourlyBurn > 0 && (
                        <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-tertiary)' }}>
                            burning <span className="mono">${hourlyBurn.toFixed(2)}/hr</span>
                        </span>
                    )}
                </div>
            ) : (
                <span className="mono" style={{ fontSize: '1.25rem', color: 'var(--text-tertiary)' }}>
                    Not available
                </span>
            )}
            {isNegative && (
                <div style={{ fontSize: 'var(--text-xs)', color: 'var(--danger)', marginTop: 4 }}>
                    Balance exceeded!
                </div>
            )}
            {isLow && !isNegative && (
                <div style={{ fontSize: 'var(--text-xs)', color: 'var(--accent-yellow, #f0a030)', marginTop: 4 }}>
                    Low balance — consider topping up
                </div>
            )}
        </div>
    );
}

export default function InstanceCostPanel({
    costData, showCostReport, setShowCostReport,
    editingBalance, setEditingBalance,
    balanceInput, setBalanceInput, onSetBalance,
}) {
    const shadeBalance = costData?.shade_balance;
    const hasShade = shadeBalance != null;
    const hasManualBalance = costData?.balance_available;

    // Fallback to manual balance only if no provider balances exist
    const showManualFallback = !hasShade;

    return (
        <>
            {/* Balance Cards */}
            <div style={{
                display: 'flex',
                gap: 'var(--space-3)',
                marginBottom: 'var(--space-4)',
            }}>
                {hasShade ? (
                    <BalanceCard
                        label="Shadeform Balance"
                        balance={shadeBalance}
                        hourlyBurn={costData?.shade_hourly_burn}
                    />
                ) : (
                    <div className="card" style={{
                        flex: 1,
                        padding: 'var(--space-3) var(--space-4)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 'var(--space-3)',
                        borderLeft: '3px solid var(--border)',
                    }}>
                        <div>
                            <div style={{
                                fontSize: 'var(--text-xs)',
                                textTransform: 'uppercase',
                                letterSpacing: '0.05em',
                                color: 'var(--text-tertiary)',
                                marginBottom: 2,
                            }}>
                                Credit Balance
                            </div>
                            {hasManualBalance ? (
                                <div style={{ display: 'flex', alignItems: 'baseline', gap: 'var(--space-3)' }}>
                                    <span className="mono" style={{
                                        fontSize: '1.5rem', fontWeight: 700,
                                        color: costData.remaining_balance < 0 ? 'var(--danger)' : costData.remaining_balance < 5 ? 'var(--accent-yellow, #f0a030)' : 'var(--success, #10b981)',
                                    }}>
                                        {formatCost(costData.remaining_balance)}
                                    </span>
                                    <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-tertiary)' }}>
                                        remaining of <span className="mono">{formatCost(costData?.balance)}</span> initial
                                    </span>
                                </div>
                            ) : (
                                <span className="mono" style={{ fontSize: '1.25rem', color: 'var(--text-tertiary)' }}>
                                    Not available
                                </span>
                            )}
                        </div>

                        <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                            {editingBalance ? (
                                <>
                                    <span className="mono" style={{ fontSize: 'var(--text-lg)', color: 'var(--text-secondary)' }}>$</span>
                                    <input
                                        className="form-input"
                                        type="number"
                                        step="0.01"
                                        min="0"
                                        value={balanceInput}
                                        onChange={(e) => setBalanceInput(e.target.value)}
                                        onKeyDown={(e) => e.key === 'Enter' && onSetBalance()}
                                        placeholder={costData?.balance?.toFixed(2) || '50.00'}
                                        style={{ width: 100, fontSize: 'var(--text-sm)' }}
                                        autoFocus
                                    />
                                    <button className="btn btn-primary" style={{ padding: '4px 10px', fontSize: 'var(--text-xs)' }} onClick={onSetBalance}>
                                        Save
                                    </button>
                                    <button className="btn" style={{ padding: '4px 8px', fontSize: 'var(--text-xs)' }} onClick={() => { setEditingBalance(false); setBalanceInput(''); }}>
                                        x
                                    </button>
                                </>
                            ) : (
                                <button
                                    className="btn"
                                    style={{ padding: '4px 12px', fontSize: 'var(--text-sm)' }}
                                    onClick={() => { setEditingBalance(true); setBalanceInput(costData?.balance?.toString() || ''); }}
                                    title="Set or update credit balance"
                                >
                                    {hasManualBalance ? 'Update' : 'Set Balance'}
                                </button>
                            )}
                        </div>
                    </div>
                )}
            </div>

            {/* Cost Report Toggle */}
            <div style={{ margin: '0 0 var(--space-4)', display: 'flex', gap: 'var(--space-2)', alignItems: 'center' }}>
                <button
                    className="btn"
                    onClick={() => setShowCostReport(!showCostReport)}
                    style={{ fontSize: 'var(--text-sm)' }}
                >
                    {showCostReport ? 'Hide Cost Report' : 'Cost Report'}
                </button>
                {costData && (
                    <span className="mono" style={{ fontSize: 'var(--text-xs)', color: 'var(--text-tertiary)' }}>
                        {costData.balance_available ? costData.hours_since_set : costData.total_hours}h total runtime · ${costData.default_hourly_rate}/hr default rate
                    </span>
                )}
            </div>

            {/* Cost Report Panel */}
            {showCostReport && costData && (
                <div className="card" style={{
                    marginBottom: 'var(--space-4)',
                    borderLeft: '3px solid var(--accent-yellow, #f0a030)',
                }}>
                    <div style={{ fontWeight: 600, color: 'var(--accent-yellow, #f0a030)', marginBottom: 'var(--space-3)' }}>
                        Instance Spending Report
                    </div>
                    {costData.instances.length > 0 ? (
                        <div className="table-container">
                            <table>
                                <thead>
                                    <tr>
                                        <th>Instance</th>
                                        <th>Status</th>
                                        <th>Started</th>
                                        <th>Runtime</th>
                                        <th>$/hr</th>
                                        <th style={{ textAlign: 'right' }}>Cost</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {costData.instances.map((c) => (
                                        <tr key={c.id} style={{ opacity: c.status === 'deleted' ? 0.5 : 1 }}>
                                            <td>
                                                <span className="mono" style={{ color: 'var(--accent)' }}>#{c.id}</span>
                                                {' '}
                                                <span style={{ color: 'var(--text-secondary)', fontSize: 'var(--text-sm)' }}>
                                                    {c.name || '—'}
                                                </span>
                                            </td>
                                            <td>
                                                <StatusBadge status={c.status} />
                                                {c.is_active && (
                                                    <span style={{
                                                        display: 'inline-block', width: 6, height: 6,
                                                        borderRadius: '50%', background: '#0f0',
                                                        marginLeft: 6, animation: 'pulse 2s infinite',
                                                    }} title="Live — cost accruing" />
                                                )}
                                            </td>
                                            <td className="mono" style={{ fontSize: 'var(--text-xs)' }}>
                                                {c.started_at ? new Date(c.started_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'}
                                            </td>
                                            <td className="mono">{formatRuntime(c.runtime_hours)}</td>
                                            <td className="mono">${c.hourly_cost.toFixed(2)}</td>
                                            <td className="mono" style={{
                                                textAlign: 'right',
                                                fontWeight: c.cost > 1 ? 600 : 400,
                                                color: c.is_active ? 'var(--accent-yellow, #f0a030)' : 'var(--text-primary)',
                                            }}>
                                                {formatCost(c.cost)}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                                <tfoot>
                                    <tr style={{ borderTop: '2px solid var(--border)', fontWeight: 700 }}>
                                        <td colSpan={3} style={{ color: 'var(--text-secondary)' }}>TOTAL</td>
                                        <td className="mono">{formatRuntime(costData.total_hours)}</td>
                                        <td></td>
                                        <td className="mono" style={{
                                            textAlign: 'right',
                                            color: 'var(--accent-yellow, #f0a030)',
                                            fontSize: 'var(--text-base)',
                                        }}>
                                            {formatCost(costData.balance_available ? costData.spending_since_set : costData.total_cost)}
                                        </td>
                                    </tr>
                                </tfoot>
                            </table>
                        </div>
                    ) : (
                        <div style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-sm)' }}>
                            No instances found for cost calculation.
                        </div>
                    )}
                </div>
            )}
        </>
    );
}
