import { describe, it, expect } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ToastProvider } from './components/Toast';
import App from './App';

// Mock all lazy-loaded pages
vi.mock('./pages/Dashboard', () => ({
    default: () => <div data-testid="dashboard-page">Dashboard Page</div>,
}));
vi.mock('./pages/Epochs', () => ({
    default: () => <div data-testid="epochs-page">Epochs Page</div>,
}));
vi.mock('./pages/Instances', () => ({
    default: () => <div data-testid="instances-page">Instances Page</div>,
}));
vi.mock('./pages/Benchmarks', () => ({
    default: () => <div data-testid="benchmarks-page">Benchmarks Page</div>,
}));
vi.mock('./pages/Governance', () => ({
    default: () => <div data-testid="governance-page">Governance Page</div>,
}));
vi.mock('./pages/MinerLab', () => ({
    default: () => <div data-testid="minerlab-page">MinerLab Page</div>,
}));

function renderApp(route = '/') {
    return render(
        <MemoryRouter initialEntries={[route]}>
            <ToastProvider>
                <App />
            </ToastProvider>
        </MemoryRouter>
    );
}

describe('App', () => {
    it('should render sidebar', async () => {
        renderApp();
        expect(screen.getByText('Meta')).toBeInTheDocument();
    });

    it('should render Dashboard page at /', async () => {
        renderApp('/');
        await waitFor(() => {
            expect(screen.getByTestId('dashboard-page')).toBeInTheDocument();
        });
    });

    it('should render Epochs page at /epochs', async () => {
        renderApp('/epochs');
        await waitFor(() => {
            expect(screen.getByTestId('epochs-page')).toBeInTheDocument();
        });
    });

    it('should render Instances page at /instances', async () => {
        renderApp('/instances');
        await waitFor(() => {
            expect(screen.getByTestId('instances-page')).toBeInTheDocument();
        });
    });

    it('should render Benchmarks page at /benchmarks', async () => {
        renderApp('/benchmarks');
        await waitFor(() => {
            expect(screen.getByTestId('benchmarks-page')).toBeInTheDocument();
        });
    });

    it('should render Governance page at /governance', async () => {
        renderApp('/governance');
        await waitFor(() => {
            expect(screen.getByTestId('governance-page')).toBeInTheDocument();
        });
    });

    it('should render MinerLab page at /miner-lab', async () => {
        renderApp('/miner-lab');
        await waitFor(() => {
            expect(screen.getByTestId('minerlab-page')).toBeInTheDocument();
        });
    });

    it('should have app-layout structure', () => {
        renderApp();
        expect(document.querySelector('.app-layout')).toBeInTheDocument();
        expect(document.querySelector('.main-content')).toBeInTheDocument();
    });
});
