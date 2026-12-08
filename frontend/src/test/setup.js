import '@testing-library/jest-dom';

// Mock localStorage
const localStorageMock = (() => {
    let store = {};
    return {
        getItem: (key) => store[key] ?? null,
        setItem: (key, value) => { store[key] = String(value); },
        removeItem: (key) => { delete store[key]; },
        clear: () => { store = {}; },
    };
})();
Object.defineProperty(window, 'localStorage', { value: localStorageMock });

// Mock window.location
Object.defineProperty(window, 'location', {
    value: {
        ...window.location,
        protocol: 'http:',
        host: 'localhost:5173',
        reload: vi.fn(),
    },
    writable: true,
});

// Mock confirm
window.confirm = vi.fn(() => true);
