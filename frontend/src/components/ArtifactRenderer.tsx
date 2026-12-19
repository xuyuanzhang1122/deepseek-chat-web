import { ActionIcon, Button, Flexbox, Modal, Spin, Tag, Text, cssVar } from '@lobehub/ui';
import { Check, Code2, Copy, Eye, Maximize2, Sparkles } from 'lucide-react';
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import type { ArtifactSegment } from '../utils/artifactParser';

export interface ArtifactRendererProps {
  messageId: string;
  artifact: ArtifactSegment;
  initialState?: Record<string, unknown>;
  appearance?: 'light' | 'dark';
  onSaveState?: (artifactIndex: number, state: Record<string, unknown>) => Promise<void> | void;
  onSendPrompt?: (text: string) => Promise<void> | void;
}

const MIN_INLINE_HEIGHT = 120;
const MAX_INLINE_HEIGHT = 900;
const DEFAULT_INLINE_HEIGHT = 280;
const SAVE_STATE_DEBOUNCE_MS = 300;

function safeJsonForScript(value: unknown): string {
  return JSON.stringify(value ?? {})
    .replace(/</g, '\\u003c')
    .replace(/>/g, '\\u003e')
    .replace(/&/g, '\\u0026')
    .replace(/\u2028/g, '\\u2028')
    .replace(/\u2029/g, '\\u2029');
}

function clampInlineHeight(height: number): number {
  if (!Number.isFinite(height) || height <= 0) return DEFAULT_INLINE_HEIGHT;
  return Math.max(MIN_INLINE_HEIGHT, Math.min(MAX_INLINE_HEIGHT, Math.ceil(height)));
}

export function buildArtifactSrcDoc(options: {
  code: string;
  lang: ArtifactSegment['lang'];
  initialState?: Record<string, unknown>;
  bridgeId: string;
  appearance: 'light' | 'dark';
}): string {
  const { code, lang, initialState, bridgeId, appearance } = options;
  const isDark = appearance === 'dark';

  const themeStyle = `<style data-ds-artifact-theme>
  :root {
    color-scheme: ${isDark ? 'dark' : 'light'};
    --ds-bg: ${isDark ? '#141414' : '#ffffff'};
    --ds-surface: ${isDark ? '#1f1f1f' : '#f7f8fa'};
    --ds-text: ${isDark ? '#f0f0f0' : '#1f2329'};
    --ds-text-secondary: ${isDark ? '#a6a6a6' : '#646a73'};
    --ds-border: ${isDark ? '#303030' : '#e5e6eb'};
    --ds-primary: ${isDark ? '#4c8dff' : '#1677ff'};
  }
  *, *::before, *::after { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    background: var(--ds-bg);
    color: var(--ds-text);
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif;
    line-height: 1.5;
  }
  body {
    padding: 14px;
    overflow-x: auto;
  }
  .ds-svg-container {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 100%;
    min-height: 100px;
  }
  .ds-svg-container svg {
    max-width: 100%;
    height: auto;
    display: block;
  }
</style>`;

  const bridgeScript = `<script data-ds-artifact-bridge>
(function () {
  var BRIDGE_ID = ${safeJsonForScript(bridgeId)};
  window.__ARTIFACT_STATE__ = ${safeJsonForScript(initialState ?? {})};

  var rawPostMessage = window.parent ? window.parent.postMessage.bind(window.parent) : null;

  function sendToParent(payload) {
    if (!rawPostMessage) return;
    var tagged = Object.assign({}, payload, { bridgeId: BRIDGE_ID });
    rawPostMessage(tagged, '*');
  }

  window.artifactBridge = {
    saveState: function (state) {
      window.__ARTIFACT_STATE__ = state;
      sendToParent({ type: 'save_state', state: state });
    },
    sendPrompt: function (text) {
      if (typeof text === 'string' && text.trim()) {
        sendToParent({ type: 'send_prompt', text: text });
      }
    }
  };

  if (rawPostMessage && window.parent && window.parent !== window) {
    try {
      Object.defineProperty(window.parent, 'postMessage', {
        configurable: true,
        value: function (data, targetOrigin, transfer) {
          if (data && typeof data === 'object' && !data.bridgeId) {
            return rawPostMessage(
              Object.assign({}, data, { bridgeId: BRIDGE_ID }),
              targetOrigin || '*',
              transfer
            );
          }
          return rawPostMessage(data, targetOrigin || '*', transfer);
        }
      });
    } catch (err) {
      // Cross-origin sandboxed parent may disallow redefining postMessage; parent verifies event.source.
    }
  }

  var lastReportedHeight = 0;
  function reportHeight() {
    var body = document.body;
    var docEl = document.documentElement;
    if (!body || !docEl) return;
    var nextHeight = Math.max(
      body.scrollHeight || 0,
      body.offsetHeight || 0,
      docEl.scrollHeight || 0
    );
    if (nextHeight > 0 && Math.abs(nextHeight - lastReportedHeight) >= 2) {
      lastReportedHeight = nextHeight;
      sendToParent({ type: 'resize', height: nextHeight });
    }
  }

  window.addEventListener('load', reportHeight);
  if (typeof ResizeObserver !== 'undefined') {
    var ro = new ResizeObserver(function () {
      reportHeight();
    });
    if (document.body) {
      ro.observe(document.body);
    } else {
      window.addEventListener('DOMContentLoaded', function () {
        if (document.body) ro.observe(document.body);
        reportHeight();
      });
    }
  }
  setTimeout(reportHeight, 60);
})();
</script>`;

  if (lang === 'artifact-svg') {
    return `<!DOCTYPE html>
<html lang="zh-CN" data-theme="${appearance}">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  ${themeStyle}
  ${bridgeScript}
</head>
<body>
  <div class="ds-svg-container">${code}</div>
</body>
</html>`;
  }

  const trimmed = code.trim();
  const isFullDoc = /^<!doctype\s+html/i.test(trimmed) || /<html[\s>]/i.test(trimmed);
  if (isFullDoc) {
    if (/<head[^>]*>/i.test(trimmed)) {
      return trimmed.replace(/<head[^>]*>/i, (match) => `${match}\n${themeStyle}\n${bridgeScript}`);
    }
    return `${themeStyle}\n${bridgeScript}\n${trimmed}`;
  }

  return `<!DOCTYPE html>
<html lang="zh-CN" data-theme="${appearance}">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  ${themeStyle}
  ${bridgeScript}
</head>
<body>
${code}
</body>
</html>`;
}

export function ArtifactRenderer({
  messageId,
  artifact,
  initialState,
  appearance = 'light',
  onSaveState,
  onSendPrompt,
}: ArtifactRendererProps) {
  const reactId = useId();
  const bridgeId = useMemo(
    () => `artifact-${messageId}-${artifact.index}-${reactId}`,
    [messageId, artifact.index, reactId],
  );

  const [viewMode, setViewMode] = useState<'preview' | 'source'>('preview');
  const [iframeHeight, setIframeHeight] = useState<number>(DEFAULT_INLINE_HEIGHT);
  const [fullscreenOpen, setFullscreenOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const [savedNotice, setSavedNotice] = useState(false);

  const inlineIframeRef = useRef<HTMLIFrameElement | null>(null);
  const fullscreenIframeRef = useRef<HTMLIFrameElement | null>(null);
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const savedNoticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Capture initial state at render/reload time so user typing inside the iframe
  // doesn't reload the iframe on every debounced saveState roundtrip.
  const initialStateRef = useRef<Record<string, unknown> | undefined>(initialState);
  const initialKeyRef = useRef<string>(`${messageId}:${artifact.index}:${artifact.code}`);
  const currentKey = `${messageId}:${artifact.index}:${artifact.code}`;
  if (initialKeyRef.current !== currentKey) {
    initialKeyRef.current = currentKey;
    initialStateRef.current = initialState;
  } else if (!initialStateRef.current && initialState) {
    initialStateRef.current = initialState;
  }

  const srcDoc = useMemo(() => {
    if (artifact.isStreaming) return '';
    return buildArtifactSrcDoc({
      code: artifact.code,
      lang: artifact.lang,
      initialState: initialStateRef.current,
      bridgeId,
      appearance,
    });
  }, [artifact.code, artifact.lang, artifact.isStreaming, bridgeId, appearance]);

  const scheduleSaveState = useCallback(
    (nextState: Record<string, unknown>) => {
      initialStateRef.current = nextState;
      if (!onSaveState) return;
      if (saveTimerRef.current) {
        clearTimeout(saveTimerRef.current);
      }
      saveTimerRef.current = setTimeout(() => {
        saveTimerRef.current = null;
        void Promise.resolve(onSaveState(artifact.index, nextState)).then(() => {
          setSavedNotice(true);
          if (savedNoticeTimerRef.current) {
            clearTimeout(savedNoticeTimerRef.current);
          }
          savedNoticeTimerRef.current = setTimeout(() => setSavedNotice(false), 1500);
        });
      }, SAVE_STATE_DEBOUNCE_MS);
    },
    [artifact.index, onSaveState],
  );

  useEffect(() => {
    return () => {
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
      if (savedNoticeTimerRef.current) clearTimeout(savedNoticeTimerRef.current);
    };
  }, []);

  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      const inlineWin = inlineIframeRef.current?.contentWindow;
      const modalWin = fullscreenIframeRef.current?.contentWindow;
      const matchesSource =
        (inlineWin !== undefined && inlineWin !== null && event.source === inlineWin) ||
        (modalWin !== undefined && modalWin !== null && event.source === modalWin);

      if (!matchesSource) return;

      const data = event.data;
      if (!data || typeof data !== 'object') return;

      const payload = data as {
        bridgeId?: unknown;
        type?: unknown;
        height?: unknown;
        state?: unknown;
        text?: unknown;
      };

      // If bridgeId is included, it must match this instance
      if (payload.bridgeId !== undefined && payload.bridgeId !== bridgeId) {
        return;
      }

      if (payload.type === 'resize' && typeof payload.height === 'number') {
        setIframeHeight(clampInlineHeight(payload.height));
      } else if (
        payload.type === 'save_state' &&
        payload.state &&
        typeof payload.state === 'object' &&
        !Array.isArray(payload.state)
      ) {
        scheduleSaveState(payload.state as Record<string, unknown>);
      } else if (payload.type === 'send_prompt' && typeof payload.text === 'string') {
        const trimmed = payload.text.trim();
        if (trimmed && onSendPrompt) {
          void onSendPrompt(trimmed);
        }
      }
    };

    window.addEventListener('message', handleMessage);
    return () => window.removeEventListener('message', handleMessage);
  }, [bridgeId, onSendPrompt, scheduleSaveState]);

  const handleCopyCode = async () => {
    try {
      await navigator.clipboard.writeText(artifact.code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // Ignore clipboard failures in restricted environments
    }
  };

  const badgeLabel = artifact.lang === 'artifact-svg' ? 'SVG' : 'HTML';

  return (
    <>
      <Flexbox
        style={{
          borderRadius: 12,
          border: `1px solid ${cssVar.colorBorderSecondary}`,
          background: cssVar.colorBgElevated,
          overflow: 'hidden',
          width: '100%',
        }}
      >
        {/* Header Toolbar */}
        <Flexbox
          horizontal
          align="center"
          justify="space-between"
          gap={8}
          style={{
            padding: '8px 12px',
            borderBottom: `1px solid ${cssVar.colorBorderSecondary}`,
            background: cssVar.colorFillQuaternary,
          }}
        >
          <Flexbox horizontal align="center" gap={8} style={{ minWidth: 0 }}>
            <Sparkles size={14} style={{ color: cssVar.colorPrimary, flexShrink: 0 }} />
            <Text ellipsis style={{ fontSize: 13, fontWeight: 600 }} title={artifact.title}>
              {artifact.title}
            </Text>
            <Tag color={artifact.lang === 'artifact-svg' ? 'purple' : 'blue'} size="small">
              {badgeLabel}
            </Tag>
            {savedNotice && (
              <Text style={{ fontSize: 11, color: cssVar.colorSuccess }}>已保存状态</Text>
            )}
          </Flexbox>

          <Flexbox horizontal align="center" gap={4} style={{ flexShrink: 0 }}>
            <Button
              icon={<Eye size={13} />}
              size="small"
              variant={viewMode === 'preview' ? 'outline' : 'text'}
              onClick={() => setViewMode('preview')}
            >
              预览
            </Button>
            <Button
              icon={<Code2 size={13} />}
              size="small"
              variant={viewMode === 'source' ? 'outline' : 'text'}
              onClick={() => setViewMode('source')}
            >
              源码
            </Button>
            <ActionIcon
              icon={copied ? Check : Copy}
              size="small"
              title={copied ? '已复制源码' : '复制源码'}
              onClick={() => void handleCopyCode()}
            />
            <ActionIcon
              disabled={artifact.isStreaming}
              icon={Maximize2}
              size="small"
              title="全屏"
              onClick={() => setFullscreenOpen(true)}
            />
          </Flexbox>
        </Flexbox>

        {/* Body */}
        {viewMode === 'source' ? (
          <pre
            className="ds-scroll-thin"
            style={{
              margin: 0,
              padding: '12px 14px',
              maxHeight: 420,
              overflow: 'auto',
              fontSize: 12,
              lineHeight: 1.6,
              background: cssVar.colorFillQuaternary,
              color: cssVar.colorText,
              fontFamily:
                "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace",
            }}
          >
            <code>{artifact.code}</code>
          </pre>
        ) : artifact.isStreaming ? (
          <Flexbox
            horizontal
            align="center"
            justify="center"
            gap={10}
            style={{
              height: 120,
              color: cssVar.colorTextSecondary,
              background: cssVar.colorBgContainer,
            }}
          >
            <Spin size="small" />
            <Text style={{ fontSize: 13, color: cssVar.colorTextSecondary }}>
              正在生成交互组件代码...
            </Text>
          </Flexbox>
        ) : (
          <iframe
            ref={inlineIframeRef}
            data-testid={`artifact-iframe-${artifact.index}`}
            sandbox="allow-scripts"
            srcDoc={srcDoc}
            style={{
              width: '100%',
              height: iframeHeight,
              border: 'none',
              display: 'block',
              background: appearance === 'dark' ? '#141414' : '#ffffff',
              transition: 'height 0.15s ease',
            }}
            title={artifact.title}
          />
        )}
      </Flexbox>

      {/* Fullscreen Modal */}
      <Modal
        footer={null}
        open={fullscreenOpen}
        title={
          <Flexbox horizontal align="center" gap={8}>
            <Sparkles size={15} style={{ color: cssVar.colorPrimary }} />
            <span>{artifact.title}</span>
            <Tag color={artifact.lang === 'artifact-svg' ? 'purple' : 'blue'} size="small">
              {badgeLabel}
            </Tag>
          </Flexbox>
        }
        width="92vw"
        onCancel={() => setFullscreenOpen(false)}
      >
        {!artifact.isStreaming && fullscreenOpen && (
          <iframe
            ref={fullscreenIframeRef}
            data-testid={`artifact-fullscreen-iframe-${artifact.index}`}
            sandbox="allow-scripts"
            srcDoc={srcDoc}
            style={{
              width: '100%',
              height: 'calc(85vh - 80px)',
              minHeight: 420,
              border: `1px solid ${cssVar.colorBorderSecondary}`,
              borderRadius: 8,
              display: 'block',
              background: appearance === 'dark' ? '#141414' : '#ffffff',
            }}
            title={`${artifact.title} (全屏)`}
          />
        )}
      </Modal>
    </>
  );
}
