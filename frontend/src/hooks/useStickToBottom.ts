import { useCallback, useEffect, useRef, useState } from 'react';

export interface UseStickToBottomOptions {
  /** Pixel distance from bottom considered "pinned". Default: 48 */
  threshold?: number;
  /** Changing dependency (e.g., message text length or count) that triggers auto-scroll while pinned */
  dependency?: unknown;
}

export interface UseStickToBottomResult<T extends HTMLElement = HTMLDivElement> {
  containerRef: React.RefObject<T | null>;
  isPinned: boolean;
  scrollToBottom: (behavior?: ScrollBehavior) => void;
}

export function useStickToBottom<T extends HTMLElement = HTMLDivElement>(
  options: UseStickToBottomOptions = {},
): UseStickToBottomResult<T> {
  const { threshold = 48, dependency } = options;
  const containerRef = useRef<T | null>(null);
  const [isPinned, setIsPinned] = useState(true);
  const isPinnedRef = useRef(true);
  const lastScrollTopRef = useRef(0);
  const touchStartYRef = useRef<number | null>(null);

  const updatePinned = useCallback((next: boolean) => {
    if (isPinnedRef.current !== next) {
      isPinnedRef.current = next;
      setIsPinned(next);
    }
  }, []);

  const isNearBottom = useCallback(
    (el: HTMLElement) => {
      const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
      return distance <= threshold;
    },
    [threshold],
  );

  const scrollToBottom = useCallback(
    (behavior: ScrollBehavior = 'smooth') => {
      const el = containerRef.current;
      if (!el) return;
      updatePinned(true);
      el.scrollTo({
        top: el.scrollHeight,
        behavior,
      });
      lastScrollTopRef.current = el.scrollHeight;
    },
    [updatePinned],
  );

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    lastScrollTopRef.current = el.scrollTop;

    const handleWheel = (event: WheelEvent) => {
      // Negative deltaY means user scrolled upward
      if (event.deltaY < 0) {
        updatePinned(false);
      }
    };

    const handleTouchStart = (event: TouchEvent) => {
      touchStartYRef.current = event.touches[0]?.clientY ?? null;
    };

    const handleTouchMove = (event: TouchEvent) => {
      const currentY = event.touches[0]?.clientY;
      if (touchStartYRef.current !== null && currentY !== undefined) {
        // Dragging finger downward scrolls content upward
        if (currentY > touchStartYRef.current + 4) {
          updatePinned(false);
        }
      }
    };

    const handleTouchEnd = () => {
      touchStartYRef.current = null;
    };

    const handleScroll = () => {
      const currentTop = el.scrollTop;
      const nearBottom = isNearBottom(el);

      if (currentTop < lastScrollTopRef.current - 2 && !nearBottom) {
        // User scrolled upward away from bottom
        updatePinned(false);
      } else if (nearBottom) {
        updatePinned(true);
      }
      lastScrollTopRef.current = currentTop;
    };

    el.addEventListener('wheel', handleWheel, { passive: true });
    el.addEventListener('touchstart', handleTouchStart, { passive: true });
    el.addEventListener('touchmove', handleTouchMove, { passive: true });
    el.addEventListener('touchend', handleTouchEnd, { passive: true });
    el.addEventListener('scroll', handleScroll, { passive: true });

    return () => {
      el.removeEventListener('wheel', handleWheel);
      el.removeEventListener('touchstart', handleTouchStart);
      el.removeEventListener('touchmove', handleTouchMove);
      el.removeEventListener('touchend', handleTouchEnd);
      el.removeEventListener('scroll', handleScroll);
    };
  }, [isNearBottom, updatePinned]);

  // Auto-scroll to bottom when content grows while pinned
  useEffect(() => {
    const el = containerRef.current;
    if (!el || !isPinnedRef.current) return;
    el.scrollTop = el.scrollHeight;
    lastScrollTopRef.current = el.scrollTop;
  }, [dependency]);

  return {
    containerRef,
    isPinned,
    scrollToBottom,
  };
}
