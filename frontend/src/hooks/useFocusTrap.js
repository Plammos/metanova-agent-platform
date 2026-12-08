import { useEffect, useRef } from 'react';

export function useFocusTrap(isOpen) {
  const ref = useRef(null);
  const previousFocus = useRef(null);

  useEffect(() => {
    if (!isOpen) return;

    previousFocus.current = document.activeElement;

    const trap = ref.current;
    if (!trap) return;

    const focusable = trap.querySelectorAll(
      'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
    );
    if (focusable.length) focusable[0].focus();

    const handleKeyDown = (e) => {
      if (e.key !== 'Tab') return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };

    trap.addEventListener('keydown', handleKeyDown);
    return () => {
      trap.removeEventListener('keydown', handleKeyDown);
      if (previousFocus.current) previousFocus.current.focus();
    };
  }, [isOpen]);

  return ref;
}
