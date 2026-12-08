import { Link } from 'react-router-dom';

export default function NotFound() {
    return (
        <div className="empty-state">
            <div className="empty-state-icon">404</div>
            <div className="empty-state-text">Page not found</div>
            <Link to="/" className="btn btn-primary" style={{ marginTop: 'var(--space-4)' }}>
                Back to Dashboard
            </Link>
        </div>
    );
}
