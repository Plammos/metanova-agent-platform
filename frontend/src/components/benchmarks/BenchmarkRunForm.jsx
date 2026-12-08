import { EmptyState } from '../Shared';
import MinerVersionPicker from '../instances/MinerVersionPicker';

export default function BenchmarkRunForm({
    activeInstances, minerOptions,
    instanceId, setInstanceId,
    epochNumber, setEpochNumber,
    codeSource, setCodeSource,
    minerVersionId, setMinerVersionId,
    timeoutSeconds, setTimeoutSeconds,
    submitLoading, submitPhase, submitError, preflightSummary,
    onSubmit,
}) {
    return (
        <form className="card benchmark-form-card" onSubmit={onSubmit} style={{ marginTop: 'var(--space-4)' }}>
            <div className="card-header"><span className="card-title">New Benchmark Run</span></div>
            {activeInstances.length === 0 ? (
                <div style={{ padding: 'var(--space-5)' }}>
                    <EmptyState icon="🖥️" text="No active/ready instances found." />
                    <div style={{ textAlign: 'center', color: 'var(--text-muted)', fontSize: 'var(--text-sm)', marginTop: 'var(--space-2)' }}>
                        Go to Instances and run setup/sync first.
                    </div>
                </div>
            ) : (
                <div className="benchmark-form-grid">
                    {/* SECTION 1: INFRASTRUCTURE */}
                    <div className="form-section-label">Infrastructure</div>
                    <div className="benchmark-form-row">
                        <div>
                            <div className="form-field-label">Instance</div>
                            <select
                                name="instance_id"
                                required
                                className="form-select"
                                disabled={submitLoading}
                                value={instanceId}
                                onChange={(e) => setInstanceId(e.target.value)}
                            >
                                <option value="">Select Active Instance</option>
                                {activeInstances.map((inst) => (
                                    <option key={inst.id} value={inst.id}>
                                        Instance #{inst.id} — {inst.gpu_type || 'GPU'}
                                    </option>
                                ))}
                            </select>
                        </div>
                        <div>
                            <div className="form-field-label">Timeout</div>
                            <div className="pill-toggle-group">
                                {[600, 900, 1800, 3600].map(t => (
                                    <button
                                        key={t}
                                        type="button"
                                        className={`pill-toggle ${String(t) === timeoutSeconds ? 'active' : ''}`}
                                        onClick={() => setTimeoutSeconds(String(t))}
                                        disabled={submitLoading}
                                    >
                                        {t / 60}m
                                    </button>
                                ))}
                            </div>
                        </div>
                    </div>

                    <div className="form-divider" />

                    {/* SECTION 2: CODE SOURCE */}
                    <div className="form-section-label">Code Source</div>
                    <div className="segmented-control">
                        {[
                            { value: 'miner_version', label: 'My Version' },
                            { value: 'instance', label: 'Input' },
                        ].map(opt => (
                            <button
                                key={opt.value}
                                type="button"
                                className={codeSource === opt.value ? 'active' : ''}
                                onClick={() => setCodeSource(opt.value)}
                                disabled={submitLoading}
                            >
                                {opt.label}
                            </button>
                        ))}
                    </div>

                    <div className="benchmark-form-row" style={{ marginTop: 'var(--space-3)' }}>
                        {codeSource === 'miner_version' && (
                            <div>
                                <div className="form-field-label">Miner Version</div>
                                <MinerVersionPicker
                                    miners={minerOptions}
                                    value={minerVersionId}
                                    onChange={setMinerVersionId}
                                    disabled={submitLoading}
                                />
                            </div>
                        )}
                        <div>
                            <div className="form-field-label">Epoch</div>
                            <input
                                name="epoch_number"
                                type="number"
                                placeholder="Epoch #"
                                required
                                className="form-input"
                                disabled={submitLoading}
                                value={epochNumber}
                                onChange={(e) => setEpochNumber(e.target.value)}
                            />
                        </div>
                    </div>

                    <div className="form-divider" />

                    {/* SECTION 3: LAUNCH */}
                    <button
                        type="submit"
                        className="btn-launch"
                        disabled={submitLoading || activeInstances.length === 0}
                    >
                        {submitLoading
                            ? (submitPhase === 'launching' ? 'Launching...' : 'Running Preflight...')
                            : 'Launch Benchmark'}
                    </button>

                    <div className="form-status-chips">
                        <span className="form-status-chip">{activeInstances.length} instance{activeInstances.length !== 1 ? 's' : ''}</span>
                        <span className="form-status-chip">{minerOptions.length} versions</span>
                    </div>
                </div>
            )}

            {submitError && (
                <div className="run-error-detail" style={{ margin: '0 var(--space-5) var(--space-4)' }}>
                    {submitError}
                </div>
            )}
            {preflightSummary && !preflightSummary.passed && (
                <div className="run-alert-banner" style={{ margin: '0 var(--space-5) var(--space-4)' }}>
                    <span className="run-alert warning">
                        Failed checks: {preflightSummary.checks.filter((c) => !c.passed).map((c) => c.name).join(', ')}
                    </span>
                </div>
            )}
        </form>
    );
}
