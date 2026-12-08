import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import {
    StatusBadge,
    StatCard,
    EmptyState,
    LoadingBar,
    PageHeader,
    ErrorBanner,
    RefreshButton,
} from './Shared';

describe('StatusBadge', () => {
    it('should render status text', () => {
        render(<StatusBadge status="active" />);
        expect(screen.getByText('active')).toBeInTheDocument();
    });

    it('should apply success class for active status', () => {
        render(<StatusBadge status="active" />);
        expect(screen.getByText('active')).toHaveClass('badge', 'success');
    });

    it('should apply error class for failed status', () => {
        render(<StatusBadge status="failed" />);
        expect(screen.getByText('failed')).toHaveClass('badge', 'error');
    });

    it('should apply warning class for pending status', () => {
        render(<StatusBadge status="pending" />);
        expect(screen.getByText('pending')).toHaveClass('badge', 'warning');
    });

    it('should apply info class for running status', () => {
        render(<StatusBadge status="running" />);
        expect(screen.getByText('running')).toHaveClass('badge', 'info');
    });

    it('should apply neutral class for unknown status', () => {
        render(<StatusBadge status="unknown_status" />);
        expect(screen.getByText('unknown_status')).toHaveClass('badge', 'neutral');
    });

    it('should handle null status gracefully', () => {
        render(<StatusBadge status={null} />);
        const badge = document.querySelector('.badge');
        expect(badge).toBeInTheDocument();
    });
});

describe('StatCard', () => {
    it('should render label and value', () => {
        render(<StatCard label="Total Epochs" value={42} />);
        expect(screen.getByText('Total Epochs')).toBeInTheDocument();
        expect(screen.getByText('42')).toBeInTheDocument();
    });

    it('should apply variant class to value', () => {
        render(<StatCard label="Score" value="0.95" variant="accent" />);
        expect(screen.getByText('0.95')).toHaveClass('stat-value', 'accent');
    });

    it('should render change text when provided', () => {
        render(<StatCard label="Score" value="0.95" change="+0.05" />);
        expect(screen.getByText('+0.05')).toBeInTheDocument();
    });

    it('should not render change when not provided', () => {
        render(<StatCard label="Score" value="0.95" />);
        expect(document.querySelector('.stat-change')).not.toBeInTheDocument();
    });
});

describe('EmptyState', () => {
    it('should render default text', () => {
        render(<EmptyState />);
        expect(screen.getByText('No data yet')).toBeInTheDocument();
    });

    it('should render custom text and icon', () => {
        render(<EmptyState icon="🔍" text="Nothing found" />);
        expect(screen.getByText('Nothing found')).toBeInTheDocument();
        expect(screen.getByText('🔍')).toBeInTheDocument();
    });
});

describe('LoadingBar', () => {
    it('should render loading bar element', () => {
        render(<LoadingBar />);
        expect(document.querySelector('.loading-bar')).toBeInTheDocument();
    });
});

describe('PageHeader', () => {
    it('should render title', () => {
        render(<PageHeader title="Dashboard" />);
        expect(screen.getByText('Dashboard')).toBeInTheDocument();
    });

    it('should render subtitle when provided', () => {
        render(<PageHeader title="Dashboard" subtitle="System Overview" />);
        expect(screen.getByText('System Overview')).toBeInTheDocument();
    });

    it('should not render subtitle when not provided', () => {
        render(<PageHeader title="Dashboard" />);
        expect(document.querySelector('.page-subtitle')).not.toBeInTheDocument();
    });

    it('should render children actions', () => {
        render(
            <PageHeader title="Test">
                <button>Action</button>
            </PageHeader>
        );
        expect(screen.getByText('Action')).toBeInTheDocument();
    });
});

describe('ErrorBanner', () => {
    it('should not render when no errors', () => {
        const { container } = render(<ErrorBanner errors={[]} />);
        expect(container.firstChild).toBeNull();
    });

    it('should not render when all errors are falsy', () => {
        const { container } = render(<ErrorBanner errors={[null, false, undefined]} />);
        expect(container.firstChild).toBeNull();
    });

    it('should render error messages', () => {
        render(<ErrorBanner errors={['System Health', null, 'Epochs']} />);
        expect(screen.getByText('Failed to load: System Health, Epochs')).toBeInTheDocument();
    });

    it('should render retry button when onRetry provided', () => {
        const onRetry = vi.fn();
        render(<ErrorBanner errors={['Error']} onRetry={onRetry} />);
        const retryBtn = screen.getByText('Retry');
        fireEvent.click(retryBtn);
        expect(onRetry).toHaveBeenCalledOnce();
    });
});

describe('RefreshButton', () => {
    it('should call onClick handler', () => {
        const onClick = vi.fn();
        render(<RefreshButton onClick={onClick} />);
        fireEvent.click(screen.getByRole('button'));
        expect(onClick).toHaveBeenCalledOnce();
    });
});
