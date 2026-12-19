import { ConfigProvider } from '@lobehub/ui';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { motion } from 'motion/react';
import type { ReactElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ArtifactRenderer } from '../components/ArtifactRenderer';
import type { ArtifactSegment } from '../utils/artifactParser';

function renderWithProvider(ui: ReactElement) {
  return render(<ConfigProvider motion={motion}>{ui}</ConfigProvider>);
}

const sampleArtifact: ArtifactSegment = {
  type: 'artifact',
  index: 0,
  lang: 'artifact-html',
  title: '房贷计算器',
  code: '<div id="app"><button id="calc">计算</button></div>',
  isStreaming: false,
};

describe('ArtifactRenderer', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('renders a sandboxed iframe with allow-scripts and WITHOUT allow-same-origin', () => {
    renderWithProvider(
      <ArtifactRenderer
        appearance="dark"
        artifact={sampleArtifact}
        initialState={{ principal: 1000000 }}
        messageId="msg-10"
      />,
    );

    expect(screen.getByText('房贷计算器')).toBeInTheDocument();
    expect(screen.getByText('HTML')).toBeInTheDocument();

    const iframe = screen.getByTestId('artifact-iframe-0') as HTMLIFrameElement;
    expect(iframe).toBeInTheDocument();
    expect(iframe.getAttribute('sandbox')).toBe('allow-scripts');
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-same-origin');

    const srcDoc = iframe.getAttribute('srcdoc') || '';
    expect(srcDoc).toContain('window.__ARTIFACT_STATE__ = {"principal":1000000}');
    expect(srcDoc).toContain('window.artifactBridge');
    expect(srcDoc).toContain('color-scheme: dark');
    expect(srcDoc).toContain('<div id="app"><button id="calc">计算</button></div>');
  });

  it('shows streaming placeholder while artifact is still streaming', () => {
    renderWithProvider(
      <ArtifactRenderer
        artifact={{ ...sampleArtifact, isStreaming: true }}
        messageId="msg-stream"
      />,
    );

    expect(screen.getByText('正在生成交互组件代码...')).toBeInTheDocument();
    expect(screen.queryByTestId('artifact-iframe-0')).not.toBeInTheDocument();
  });

  it('toggles between Preview and Source views', () => {
    renderWithProvider(<ArtifactRenderer artifact={sampleArtifact} messageId="msg-toggle" />);

    expect(screen.getByTestId('artifact-iframe-0')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /源码/ }));
    expect(screen.queryByTestId('artifact-iframe-0')).not.toBeInTheDocument();
    expect(screen.getByText(sampleArtifact.code)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /预览/ }));
    expect(screen.getByTestId('artifact-iframe-0')).toBeInTheDocument();
  });

  it('handles resize, debounced save_state, and send_prompt postMessage bridge events', () => {
    const onSaveState = vi.fn();
    const onSendPrompt = vi.fn();

    renderWithProvider(
      <ArtifactRenderer
        artifact={sampleArtifact}
        messageId="msg-bridge"
        onSaveState={onSaveState}
        onSendPrompt={onSendPrompt}
      />,
    );

    const iframe = screen.getByTestId('artifact-iframe-0') as HTMLIFrameElement;
    const fakeContentWindow = {} as Window;
    Object.defineProperty(iframe, 'contentWindow', {
      configurable: true,
      get: () => fakeContentWindow,
    });

    // Extract injected bridgeId from srcDoc
    const srcDoc = iframe.getAttribute('srcdoc') || '';
    const bridgeIdMatch = /var BRIDGE_ID = "([^"]+)"/.exec(srcDoc);
    expect(bridgeIdMatch?.[1]).toBeTruthy();
    const bridgeId = bridgeIdMatch![1];

    // 1. Resize event updates iframe height (clamped between 120 and 900)
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          source: fakeContentWindow,
          data: { bridgeId, type: 'resize', height: 520 },
        }),
      );
    });
    expect(iframe.style.height).toBe('520px');

    // Clamp overly large height to 900px
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          source: fakeContentWindow,
          data: { bridgeId, type: 'resize', height: 2400 },
        }),
      );
    });
    expect(iframe.style.height).toBe('900px');

    // 2. save_state event is debounced (~300ms)
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          source: fakeContentWindow,
          data: { bridgeId, type: 'save_state', state: { years: 20 } },
        }),
      );
      window.dispatchEvent(
        new MessageEvent('message', {
          source: fakeContentWindow,
          data: { bridgeId, type: 'save_state', state: { years: 30 } },
        }),
      );
    });
    expect(onSaveState).not.toHaveBeenCalled();

    act(() => {
      vi.advanceTimersByTime(310);
    });
    expect(onSaveState).toHaveBeenCalledTimes(1);
    expect(onSaveState).toHaveBeenCalledWith(0, { years: 30 });

    // 3. send_prompt event dispatches follow-up prompt immediately
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          source: fakeContentWindow,
          data: { bridgeId, type: 'send_prompt', text: '请帮我对比等额本息和等额本金' },
        }),
      );
    });
    expect(onSendPrompt).toHaveBeenCalledTimes(1);
    expect(onSendPrompt).toHaveBeenCalledWith('请帮我对比等额本息和等额本金');

    // 4. Messages from another source or mismatched bridgeId are ignored
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          source: {} as Window,
          data: { bridgeId, type: 'send_prompt', text: 'evil prompt' },
        }),
      );
      window.dispatchEvent(
        new MessageEvent('message', {
          source: fakeContentWindow,
          data: { bridgeId: 'wrong-bridge-id', type: 'send_prompt', text: 'wrong bridge' },
        }),
      );
    });
    expect(onSendPrompt).toHaveBeenCalledTimes(1);
  });
});
