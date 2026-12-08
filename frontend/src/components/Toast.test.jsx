import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { ToastProvider, useToast } from './Toast';

function TestComponent() {
    const toast = useToast();
    return (
        <div>
            <button onClick={() => toast.success('Success!')}>Show Success</button>
            <button onClick={() => toast.error('Error!')}>Show Error</button>
            <button onClick={() => toast.info('Info!')}>Show Info</button>
            <button onClick={() => toast.warn('Warning!')}>Show Warn</button>
        </div>
    );
}

describe('Toast', () => {
    beforeEach(() => {
        vi.useFakeTimers();
    });

    it('should render children', () => {
        render(
            <ToastProvider>
                <div>Child content</div>
            </ToastProvider>
        );
        expect(screen.getByText('Child content')).toBeInTheDocument();
    });

    it('should throw when useToast is used outside provider', () => {
        const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
        expect(() => {
            render(<TestComponent />);
        }).toThrow('useToast must be used within ToastProvider');
        spy.mockRestore();
    });

    it('should show success toast', () => {
        render(
            <ToastProvider>
                <TestComponent />
            </ToastProvider>
        );

        fireEvent.click(screen.getByText('Show Success'));
        expect(screen.getByText('Success!')).toBeInTheDocument();
    });

    it('should show error toast', () => {
        render(
            <ToastProvider>
                <TestComponent />
            </ToastProvider>
        );

        fireEvent.click(screen.getByText('Show Error'));
        expect(screen.getByText('Error!')).toBeInTheDocument();
    });

    it('should dismiss toast on click', () => {
        render(
            <ToastProvider>
                <TestComponent />
            </ToastProvider>
        );

        fireEvent.click(screen.getByText('Show Info'));
        expect(screen.getByText('Info!')).toBeInTheDocument();

        // Click close button
        const closeBtn = screen.getByText('✕');
        fireEvent.click(closeBtn);

        // Wait for exit animation
        act(() => {
            vi.advanceTimersByTime(300);
        });

        expect(screen.queryByText('Info!')).not.toBeInTheDocument();
    });

    it('should auto-dismiss after duration', () => {
        render(
            <ToastProvider>
                <TestComponent />
            </ToastProvider>
        );

        fireEvent.click(screen.getByText('Show Success'));
        expect(screen.getByText('Success!')).toBeInTheDocument();

        // Default success duration is 4000ms + 300ms exit animation
        act(() => {
            vi.advanceTimersByTime(4300);
        });

        expect(screen.queryByText('Success!')).not.toBeInTheDocument();
    });
});
