import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useStickToBottom } from '../hooks/useStickToBottom';

function ScrollHarness({
  dependency,
  threshold = 48,
}: {
  dependency: number;
  threshold?: number;
}) {
  const { containerRef, isPinned, scrollToBottom } = useStickToBottom<HTMLDivElement>({
    threshold,
    dependency,
  });

  return (
    <div>
      <div data-testid="pinned-state">{isPinned ? 'pinned' : 'unpinned'}</div>
      <button data-testid="scroll-btn" type="button" onClick={() => scrollToBottom('smooth')}>
        Scroll Bottom
      </button>
      <div ref={containerRef} data-testid="scroll-container" />
    </div>
  );
}

function mockScrollMetrics(
  el: HTMLElement,
  metrics: { scrollHeight: number; clientHeight: number; scrollTop: number },
) {
  let currentScrollTop = metrics.scrollTop;
  let currentScrollHeight = metrics.scrollHeight;
  const clientHeight = metrics.clientHeight;

  Object.defineProperty(el, 'scrollHeight', {
    configurable: true,
    get: () => currentScrollHeight,
  });
  Object.defineProperty(el, 'clientHeight', {
    configurable: true,
    get: () => clientHeight,
  });
  Object.defineProperty(el, 'scrollTop', {
    configurable: true,
    get: () => currentScrollTop,
    set: (val: number) => {
      currentScrollTop = val;
    },
  });

  const scrollToSpy = vi.fn((opts?: ScrollToOptions | number, y?: number) => {
    if (typeof opts === 'object' && opts !== null && typeof opts.top === 'number') {
      currentScrollTop = opts.top;
    } else if (typeof y === 'number') {
      currentScrollTop = y;
    }
  });
  el.scrollTo = scrollToSpy as unknown as typeof el.scrollTo;

  return {
    setScrollHeight: (h: number) => {
      currentScrollHeight = h;
    },
    setScrollTop: (t: number) => {
      currentScrollTop = t;
    },
    getScrollTop: () => currentScrollTop,
    scrollToSpy,
  };
}

describe('useStickToBottom', () => {
  it('starts pinned and auto-scrolls to bottom when dependency updates', () => {
    const { rerender } = render(<ScrollHarness dependency={1} />);
    const container = screen.getByTestId('scroll-container');
    const metrics = mockScrollMetrics(container, {
      scrollHeight: 600,
      clientHeight: 300,
      scrollTop: 300,
    });

    expect(screen.getByTestId('pinned-state')).toHaveTextContent('pinned');

    // Simulate new streaming content increasing scrollHeight
    metrics.setScrollHeight(900);
    rerender(<ScrollHarness dependency={2} />);

    expect(metrics.getScrollTop()).toBe(900);
    expect(screen.getByTestId('pinned-state')).toHaveTextContent('pinned');
  });

  it('unpins immediately on upward wheel event and stops auto-scrolling', () => {
    const { rerender } = render(<ScrollHarness dependency={1} />);
    const container = screen.getByTestId('scroll-container');
    const metrics = mockScrollMetrics(container, {
      scrollHeight: 800,
      clientHeight: 300,
      scrollTop: 500,
    });

    fireEvent.wheel(container, { deltaY: -40 });
    expect(screen.getByTestId('pinned-state')).toHaveTextContent('unpinned');

    // Content grows while unpinned -> scrollTop must NOT jump to bottom
    metrics.setScrollHeight(1200);
    rerender(<ScrollHarness dependency={2} />);
    expect(metrics.getScrollTop()).toBe(500);
  });

  it('unpins on upward scroll away from bottom and re-pins when scrolling near bottom', () => {
    render(<ScrollHarness dependency={1} threshold={48} />);
    const container = screen.getByTestId('scroll-container');
    const metrics = mockScrollMetrics(container, {
      scrollHeight: 1000,
      clientHeight: 400,
      scrollTop: 600,
    });

    // Establish baseline at bottom
    fireEvent.scroll(container);
    expect(screen.getByTestId('pinned-state')).toHaveTextContent('pinned');

    // Scroll upward well away from bottom (distance = 1000 - 200 - 400 = 400 > 48)
    metrics.setScrollTop(200);
    fireEvent.scroll(container);
    expect(screen.getByTestId('pinned-state')).toHaveTextContent('unpinned');

    // Scroll back within threshold (distance = 1000 - 570 - 400 = 30 <= 48)
    metrics.setScrollTop(570);
    fireEvent.scroll(container);
    expect(screen.getByTestId('pinned-state')).toHaveTextContent('pinned');
  });

  it('re-pins and scrolls to bottom when scrollToBottom() is called', () => {
    render(<ScrollHarness dependency={1} />);
    const container = screen.getByTestId('scroll-container');
    const metrics = mockScrollMetrics(container, {
      scrollHeight: 1000,
      clientHeight: 400,
      scrollTop: 100,
    });

    fireEvent.wheel(container, { deltaY: -20 });
    expect(screen.getByTestId('pinned-state')).toHaveTextContent('unpinned');

    act(() => {
      fireEvent.click(screen.getByTestId('scroll-btn'));
    });

    expect(screen.getByTestId('pinned-state')).toHaveTextContent('pinned');
    expect(metrics.scrollToSpy).toHaveBeenCalledWith({
      top: 1000,
      behavior: 'smooth',
    });
    expect(metrics.getScrollTop()).toBe(1000);
  });
});
