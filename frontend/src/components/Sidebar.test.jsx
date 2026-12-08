import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Sidebar from './Sidebar';

function renderSidebar(initialRoute = '/') {
    return render(
        <MemoryRouter initialEntries={[initialRoute]}>
            <Sidebar />
        </MemoryRouter>
    );
}

describe('Sidebar', () => {
    it('should render brand name', () => {
        renderSidebar();
        expect(screen.getByText('Meta')).toBeInTheDocument();
        expect(screen.getByText('Nova')).toBeInTheDocument();
    });

    it('should render all navigation sections', () => {
        renderSidebar();
        expect(screen.getByText('Data')).toBeInTheDocument();
        expect(screen.getByText('Operations')).toBeInTheDocument();
        expect(screen.getByText('System')).toBeInTheDocument();
    });

    it('should render all navigation links', () => {
        renderSidebar();
        expect(screen.getByText('Dashboard')).toBeInTheDocument();
        expect(screen.getByText('Epochs')).toBeInTheDocument();
        expect(screen.getByText('Instances')).toBeInTheDocument();
        expect(screen.getByText('Benchmarks')).toBeInTheDocument();
        expect(screen.getByText('Miner Lab')).toBeInTheDocument();
        expect(screen.getByText('Governance')).toBeInTheDocument();
    });

    it('should highlight active link for Dashboard', () => {
        renderSidebar('/');
        const dashboardLink = screen.getByText('Dashboard').closest('a');
        expect(dashboardLink).toHaveClass('active');
    });

    it('should highlight active link for Epochs page', () => {
        renderSidebar('/epochs');
        const epochsLink = screen.getByText('Epochs').closest('a');
        expect(epochsLink).toHaveClass('active');
    });

    it('should render version info', () => {
        renderSidebar();
        expect(screen.getByText('SN68 • v1.0.0')).toBeInTheDocument();
    });

    it('should have correct link paths', () => {
        renderSidebar();
        const links = [
            { label: 'Dashboard', to: '/' },
            { label: 'Epochs', to: '/epochs' },
            { label: 'Instances', to: '/instances' },
            { label: 'Benchmarks', to: '/benchmarks' },
            { label: 'Governance', to: '/governance' },
        ];

        links.forEach(({ label, to }) => {
            const link = screen.getByText(label).closest('a');
            expect(link).toHaveAttribute('href', to);
        });
    });
});
