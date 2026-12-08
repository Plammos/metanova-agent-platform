import { lazy, Suspense } from 'react';
import { Routes, Route, useRouteError, Link } from 'react-router-dom';
import Sidebar from './components/Sidebar';
import { LoadingBar } from './components/Shared';
import NotFound from './components/NotFound';

const DashboardPage = lazy(() => import('./pages/Dashboard'));
const EpochsPage = lazy(() => import('./pages/Epochs'));
const InstancesPage = lazy(() => import('./pages/Instances'));
const BenchmarksPage = lazy(() => import('./pages/Benchmarks'));
const GovernancePage = lazy(() => import('./pages/Governance'));
const MinerLabPage = lazy(() => import('./pages/MinerLab'));

function RouteError() {
    const error = useRouteError();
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
                {error?.message || String(error)}
            </pre>
            <Link to="/" className="btn btn-primary" style={{ marginTop: 'var(--space-4)' }}>
                Back to Dashboard
            </Link>
        </div>
    );
}

export default function App() {
    return (
        <div className="app-layout">
            <Sidebar />
            <main className="main-content">
                <Suspense fallback={<LoadingBar />}>
                    <Routes>
                        <Route path="/" element={<DashboardPage />} errorElement={<RouteError />} />
                        <Route path="/epochs" element={<EpochsPage />} errorElement={<RouteError />} />
                        <Route path="/instances" element={<InstancesPage />} errorElement={<RouteError />} />
                        <Route path="/benchmarks" element={<BenchmarksPage />} errorElement={<RouteError />} />
                        <Route path="/governance" element={<GovernancePage />} errorElement={<RouteError />} />
                        <Route path="/miner-lab" element={<MinerLabPage />} errorElement={<RouteError />} />
                        <Route path="*" element={<NotFound />} />
                    </Routes>
                </Suspense>
            </main>
        </div>
    );
}
