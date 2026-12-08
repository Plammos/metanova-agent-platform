import { Component } from 'react';

export default class ErrorBoundary extends Component {
    constructor(props) {
        super(props);
        this.state = { hasError: false, error: null };
    }

    static getDerivedStateFromError(error) {
        return { hasError: true, error };
    }

    render() {
        if (this.state.hasError) {
            return (
                <div className="empty-state" style={{ padding: 'var(--space-8)' }}>
                    <div className="empty-state-icon">💥</div>
                    <div className="empty-state-text">Something went wrong</div>
                    <pre className="mono" style={{
                        color: 'var(--error)',
                        background: 'var(--bg-tertiary)',
                        padding: 'var(--space-4)',
                        borderRadius: 'var(--radius-md)',
                        maxWidth: '600px',
                        margin: '0 auto',
                        overflow: 'auto',
                        fontSize: 'var(--text-xs)',
                    }}>
                        {this.state.error?.message}
                    </pre>
                    <button
                        className="btn btn-primary"
                        style={{ marginTop: 'var(--space-4)' }}
                        onClick={() => {
                            this.setState({ hasError: false, error: null });
                            window.location.reload();
                        }}
                    >
                        Reload
                    </button>
                </div>
            );
        }
        return this.props.children;
    }
}
