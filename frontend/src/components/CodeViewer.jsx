import { useState, useEffect } from 'react';
import { api } from '../api/client';
import { useFocusTrap } from '../hooks/useFocusTrap';
import { Check, FileCode, Eye, Zap } from 'lucide-react';

function DiffView({ diff }) {
    if (!diff || diff === 'No differences found.') {
        return (
            <div style={{ padding: 'var(--space-6)', textAlign: 'center', color: 'var(--text-muted)' }}>
                <Check size={16} style={{ marginRight: 6, verticalAlign: 'middle' }} /> Files are identical — no differences found.
            </div>
        );
    }

    return (
        <pre style={{
            margin: 0, padding: 'var(--space-3)', fontFamily: 'var(--font-mono)',
            fontSize: '13px', lineHeight: 1.6, overflowX: 'auto', whiteSpace: 'pre',
        }}>
            {diff.split('\n').map((line, i) => {
                let bg = 'transparent';
                let color = 'var(--text-secondary)';
                if (line.startsWith('+') && !line.startsWith('+++')) {
                    bg = 'rgba(16,185,129,0.12)'; color = '#34d399';
                } else if (line.startsWith('-') && !line.startsWith('---')) {
                    bg = 'rgba(239,68,68,0.12)'; color = '#f87171';
                } else if (line.startsWith('@@')) {
                    bg = 'rgba(14,165,233,0.1)'; color = '#38bdf8';
                }
                return (
                    <div key={i} style={{ background: bg, color, padding: '0 var(--space-2)', margin: '0 calc(-1 * var(--space-3))' }}>
                        {line}
                    </div>
                );
            })}
        </pre>
    );
}

function ModalWrapper({ onClose, children }) {
    return (
        <div style={{
            position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.7)',
            backdropFilter: 'blur(4px)', zIndex: 1000,
            display: 'flex', justifyContent: 'center', alignItems: 'center',
            padding: 'var(--space-4)',
        }} onClick={onClose} role="dialog" aria-modal="true" aria-label="Code viewer">
            {children}
        </div>
    );
}

function EmbeddedWrapper({ children }) {
    return <div>{children}</div>;
}

export default function CodeViewer({ versionName, allVersions, onClose, embedded = false }) {
    const [files, setFiles] = useState([]);
    const [selectedFile, setSelectedFile] = useState(null);
    const [code, setCode] = useState('');
    const [loading, setLoading] = useState(true);
    const [mode, setMode] = useState('view'); // 'view' | 'diff'
    const [diffTarget, setDiffTarget] = useState('');
    const [diffContent, setDiffContent] = useState('');
    const [diffLoading, setDiffLoading] = useState(false);
    const focusTrapRef = useFocusTrap(!embedded);

    // Load file list
    useEffect(() => {
        let active = true;
        (async () => {
            setLoading(true);
            try {
                const data = await api.miners.files(versionName);
                if (active) {
                    setFiles(data.files || []);
                    if (data.files?.length > 0) {
                        setSelectedFile(data.files[0].name);
                    }
                }
            } catch (err) {
                console.error('Failed to load files:', err);
            } finally {
                if (active) setLoading(false);
            }
        })();
        return () => { active = false; };
    }, [versionName]);

    // Load file content
    useEffect(() => {
        if (!selectedFile) return;
        let active = true;
        (async () => {
            try {
                const content = await api.miners.code(versionName, selectedFile);
                if (active) setCode(content);
            } catch (err) {
                if (active) setCode(`// Error loading file: ${err.message}`);
            }
        })();
        return () => { active = false; };
    }, [versionName, selectedFile]);

    // Load diff
    useEffect(() => {
        if (mode !== 'diff' || !diffTarget || !selectedFile) return;
        let active = true;
        (async () => {
            setDiffLoading(true);
            try {
                const diff = await api.miners.diff(diffTarget, versionName, selectedFile);
                if (active) setDiffContent(diff);
            } catch (err) {
                if (active) setDiffContent(`Error: ${err.message}`);
            } finally {
                if (active) setDiffLoading(false);
            }
        })();
        return () => { active = false; };
    }, [mode, diffTarget, selectedFile, versionName]);

    const otherVersions = allVersions?.filter(v => v.name !== versionName) || [];

    const Wrapper = embedded ? EmbeddedWrapper : ModalWrapper;

    return (
        <Wrapper onClose={onClose}>
            <div ref={focusTrapRef} style={{
                background: 'var(--surface-1)', borderRadius: 'var(--radius-lg)',
                border: '1px solid var(--border)',
                boxShadow: embedded ? 'none' : '0 24px 48px rgba(0,0,0,0.5)',
                width: embedded ? '100%' : '90vw',
                maxWidth: embedded ? '100%' : '1200px',
                height: embedded ? 'auto' : '80vh',
                minHeight: embedded ? '400px' : undefined,
                display: 'flex', flexDirection: 'column', overflow: 'hidden',
            }} onClick={e => e.stopPropagation()}>

                {/* Header */}
                <div style={{
                    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                    padding: 'var(--space-3) var(--space-4)', borderBottom: '1px solid var(--border)',
                    background: 'var(--surface-2)',
                }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)' }}>
                        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600 }}>
                            <FileCode size={14} style={{ marginRight: 6 }} /> {versionName}
                        </span>

                        {/* View/Diff toggle */}
                        <div style={{ display: 'flex', gap: '2px', background: 'var(--surface-1)', borderRadius: 'var(--radius-sm)', padding: '2px' }}>
                            {['view', 'diff'].map(m => (
                                <button key={m} className="btn" onClick={() => setMode(m)} style={{
                                    fontSize: 'var(--text-xs)', padding: '3px 10px',
                                    background: mode === m ? 'var(--surface-3)' : 'transparent',
                                    color: mode === m ? 'var(--text-primary)' : 'var(--text-muted)',
                                    borderRadius: 'var(--radius-sm)',
                                }}>
                                    {m === 'view' ? <><Eye size={12} style={{ marginRight: 4 }} /> View</> : <><Zap size={12} style={{ marginRight: 4 }} /> Diff</>}
                                </button>
                            ))}
                        </div>

                        {mode === 'diff' && otherVersions.length > 0 && (
                            <select
                                value={diffTarget}
                                onChange={e => setDiffTarget(e.target.value)}
                                style={{
                                    background: 'var(--surface-1)', color: 'var(--text-primary)',
                                    border: '1px solid var(--border)', borderRadius: 'var(--radius-sm)',
                                    padding: '3px 8px', fontSize: 'var(--text-xs)', fontFamily: 'var(--font-mono)',
                                }}
                            >
                                <option value="">Compare with...</option>
                                {otherVersions.map(v => (
                                    <option key={v.name} value={v.name}>{v.name}</option>
                                ))}
                            </select>
                        )}
                    </div>

                    <button className="btn" onClick={onClose} style={{ fontSize: 'var(--text-sm)', padding: '4px 10px' }}>
                        ✕ Close
                    </button>
                </div>

                {/* Body */}
                <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>
                    {/* File sidebar */}
                    <div style={{
                        width: '220px', flexShrink: 0, borderRight: '1px solid var(--border)',
                        overflow: 'auto', background: 'var(--surface-2)',
                        padding: 'var(--space-2) 0',
                    }}>
                        {loading ? (
                            <div style={{ padding: 'var(--space-3)', color: 'var(--text-muted)', fontSize: 'var(--text-sm)' }}>
                                Loading files...
                            </div>
                        ) : files.length === 0 ? (
                            <div style={{ padding: 'var(--space-3)', color: 'var(--text-muted)', fontSize: 'var(--text-sm)' }}>
                                No Python files found.
                            </div>
                        ) : files.map(f => (
                            <button
                                key={f.name}
                                onClick={() => setSelectedFile(f.name)}
                                className="btn"
                                style={{
                                    display: 'block', width: '100%', textAlign: 'left',
                                    padding: 'var(--space-2) var(--space-3)',
                                    background: selectedFile === f.name ? 'var(--surface-3)' : 'transparent',
                                    color: selectedFile === f.name ? 'var(--accent)' : 'var(--text-secondary)',
                                    borderRadius: 0, fontSize: 'var(--text-sm)',
                                    fontFamily: 'var(--font-mono)',
                                    borderLeft: selectedFile === f.name ? '2px solid var(--accent)' : '2px solid transparent',
                                }}
                            >
                                <div>{f.name}</div>
                                <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
                                    {f.lines} lines
                                </div>
                            </button>
                        ))}
                    </div>

                    {/* Code panel */}
                    <div style={{ flex: 1, overflow: 'auto', background: 'var(--bg)' }}>
                        {mode === 'diff' && diffTarget ? (
                            diffLoading ? (
                                <div style={{ padding: 'var(--space-6)', color: 'var(--text-muted)', textAlign: 'center' }}>
                                    Computing diff...
                                </div>
                            ) : (
                                <DiffView diff={diffContent} />
                            )
                        ) : (
                            <pre style={{
                                margin: 0, padding: 'var(--space-3)', fontFamily: 'var(--font-mono)',
                                fontSize: '13px', lineHeight: 1.6, overflowX: 'auto', whiteSpace: 'pre',
                                color: 'var(--text-secondary)',
                            }}>
                                {code.split('\n').map((line, i) => (
                                    <div key={i} style={{ display: 'flex' }}>
                                        <span style={{
                                            width: '45px', flexShrink: 0, textAlign: 'right',
                                            paddingRight: 'var(--space-3)', color: 'var(--text-muted)',
                                            userSelect: 'none', opacity: 0.5,
                                        }}>
                                            {i + 1}
                                        </span>
                                        <span>{line}</span>
                                    </div>
                                ))}
                            </pre>
                        )}
                    </div>
                </div>
            </div>
        </Wrapper>
    );
}
