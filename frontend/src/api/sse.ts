import type {
  SSEArtifactMetaPayload,
  SSECanceledPayload,
  SSEDeltaPayload,
  SSEDonePayload,
  SSEErrorPayload,
  SSESnapshotPayload,
} from '../types/api';
import { getAuthToken } from './client';

export interface ParsedSSEEvent {
  id: string | null;
  event: string;
  data: string;
}

export interface StreamCheckpoint {
  lastEventId: string;
  content: string;
  reasoning_content: string;
}

const CURSOR_STORAGE_PREFIX = 'deepseek_sse_cursor:';
const memoryCheckpoints = new Map<string, StreamCheckpoint>();

function storageKey(messageId: string): string {
  return `${CURSOR_STORAGE_PREFIX}${messageId}`;
}

export function getStreamCheckpoint(messageId: string): StreamCheckpoint | null {
  const inMem = memoryCheckpoints.get(messageId);
  if (inMem) return inMem;

  try {
    const raw = sessionStorage.getItem(storageKey(messageId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StreamCheckpoint>;
    if (typeof parsed.lastEventId === 'string' && parsed.lastEventId) {
      const checkpoint: StreamCheckpoint = {
        lastEventId: parsed.lastEventId,
        content: typeof parsed.content === 'string' ? parsed.content : '',
        reasoning_content:
          typeof parsed.reasoning_content === 'string' ? parsed.reasoning_content : '',
      };
      memoryCheckpoints.set(messageId, checkpoint);
      return checkpoint;
    }
  } catch {
    // Ignore storage errors
  }
  return null;
}

export function saveStreamCheckpoint(messageId: string, checkpoint: StreamCheckpoint): void {
  memoryCheckpoints.set(messageId, checkpoint);
  try {
    sessionStorage.setItem(storageKey(messageId), JSON.stringify(checkpoint));
  } catch {
    // Ignore quota/storage errors
  }
}

export function clearStreamCheckpoint(messageId: string): void {
  memoryCheckpoints.delete(messageId);
  try {
    sessionStorage.removeItem(storageKey(messageId));
  } catch {
    // Ignore storage errors
  }
}

/**
 * Incremental SSE parser that cleanly handles chunk boundaries, CRLF/LF newlines,
 * multi-line data fields, comments (`: keepalive`), id:, and event: lines.
 */
export class SSEParser {
  private buffer = '';
  private eventId: string | null = null;
  private eventType = 'message';
  private dataLines: string[] = [];

  feed(chunk: string): ParsedSSEEvent[] {
    const events: ParsedSSEEvent[] = [];
    this.buffer += chunk;

    // Normalize \r\n and standalone \r into \n, keeping a trailing \r buffered
    // in case \n arrives in the next chunk.
    let processUntil = this.buffer.length;
    if (this.buffer.endsWith('\r')) {
      processUntil -= 1;
    }

    const segment = this.buffer.slice(0, processUntil).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
    const lastNewline = segment.lastIndexOf('\n');
    if (lastNewline === -1) {
      return events;
    }

    const complete = segment.slice(0, lastNewline);
    const remainder = segment.slice(lastNewline + 1) + this.buffer.slice(processUntil);
    this.buffer = remainder;

    const lines = complete.split('\n');
    for (const line of lines) {
      if (line === '') {
        const flushed = this.flushEvent();
        if (flushed) events.push(flushed);
        continue;
      }

      if (line.startsWith(':')) {
        // SSE comment / keepalive
        continue;
      }

      const colonIdx = line.indexOf(':');
      let field: string;
      let value: string;
      if (colonIdx === -1) {
        field = line;
        value = '';
      } else {
        field = line.slice(0, colonIdx);
        value = line.slice(colonIdx + 1);
        if (value.startsWith(' ')) {
          value = value.slice(1);
        }
      }

      if (field === 'id') {
        this.eventId = value;
      } else if (field === 'event') {
        this.eventType = value || 'message';
      } else if (field === 'data') {
        this.dataLines.push(value);
      }
    }

    return events;
  }

  flush(): ParsedSSEEvent[] {
    const events: ParsedSSEEvent[] = [];
    if (this.buffer.length > 0) {
      events.push(...this.feed('\n\n'));
    } else {
      const flushed = this.flushEvent();
      if (flushed) events.push(flushed);
    }
    return events;
  }

  private flushEvent(): ParsedSSEEvent | null {
    if (this.dataLines.length === 0 && this.eventId === null && this.eventType === 'message') {
      return null;
    }
    const event: ParsedSSEEvent = {
      id: this.eventId,
      event: this.eventType,
      data: this.dataLines.join('\n'),
    };
    this.eventId = null;
    this.eventType = 'message';
    this.dataLines = [];
    return event;
  }
}

export interface StreamMessageCallbacks {
  /** Called via requestAnimationFrame with batched deltas */
  onDeltaBatch: (batch: {
    contentDelta: string;
    reasoningDelta: string;
    resetBeforeApply: boolean;
    lastEventId: string | null;
  }) => void;
  onSnapshot?: (snapshot: SSESnapshotPayload) => void;
  onArtifactMeta?: (meta: SSEArtifactMetaPayload) => void;
  onToolCall?: (payload: unknown) => void;
  onToolResult?: (payload: unknown) => void;
  onDone?: (payload: SSEDonePayload) => void;
  onCanceled?: (payload: SSECanceledPayload) => void;
  onError?: (payload: SSEErrorPayload) => void;
  onClose?: () => void;
}

export interface ResumableStreamOptions {
  messageId: string;
  initialContent?: string;
  initialReasoning?: string;
  maxRetries?: number;
  baseRetryDelayMs?: number;
  signal?: AbortSignal;
  callbacks: StreamMessageCallbacks;
}

const TERMINAL_EVENTS = new Set(['done', 'canceled', 'error']);

function scheduleFrame(cb: () => void): { cancel: () => void } {
  if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
    const handle = window.requestAnimationFrame(cb);
    return { cancel: () => window.cancelAnimationFrame(handle) };
  }
  const handle = setTimeout(cb, 16);
  return { cancel: () => clearTimeout(handle) };
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Aborted', 'AbortError'));
      return;
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

/**
 * Starts a resumable SSE connection to GET /api/messages/{messageId}/stream.
 * Uses fetch + ReadableStream so Authorization: Bearer <token> and Last-Event-ID
 * headers are sent reliably. Batches reasoning_delta and content_delta via rAF.
 *
 * Returns an AbortController that cleanly closes the client stream without
 * canceling the backend generation task.
 */
export function startResumableMessageStream(options: ResumableStreamOptions): AbortController {
  const {
    messageId,
    initialContent = '',
    initialReasoning = '',
    maxRetries = 6,
    baseRetryDelayMs = 800,
    callbacks,
  } = options;

  const controller = new AbortController();
  if (options.signal) {
    if (options.signal.aborted) {
      controller.abort();
    } else {
      options.signal.addEventListener('abort', () => controller.abort(), { once: true });
    }
  }

  const existingCheckpoint = getStreamCheckpoint(messageId);
  let lastEventId: string | null = existingCheckpoint?.lastEventId ?? null;
  let accContent =
    existingCheckpoint && existingCheckpoint.content.length >= initialContent.length
      ? existingCheckpoint.content
      : initialContent;
  let accReasoning =
    existingCheckpoint && existingCheckpoint.reasoning_content.length >= initialReasoning.length
      ? existingCheckpoint.reasoning_content
      : initialReasoning;

  // If we have no saved cursor and start from 0-0, the first delta from Redis
  // replays from the beginning, so we tell the consumer to reset once before applying.
  let needsFullReplayReset = lastEventId === null && (accContent.length > 0 || accReasoning.length > 0);

  let pendingContentDelta = '';
  let pendingReasoningDelta = '';
  let pendingReset = false;
  let rafHandle: { cancel: () => void } | null = null;

  const flushDeltasNow = () => {
    if (rafHandle) {
      rafHandle.cancel();
      rafHandle = null;
    }
    if (!pendingContentDelta && !pendingReasoningDelta && !pendingReset) {
      return;
    }
    const batch = {
      contentDelta: pendingContentDelta,
      reasoningDelta: pendingReasoningDelta,
      resetBeforeApply: pendingReset,
      lastEventId,
    };
    pendingContentDelta = '';
    pendingReasoningDelta = '';
    pendingReset = false;

    if (lastEventId) {
      saveStreamCheckpoint(messageId, {
        lastEventId,
        content: accContent,
        reasoning_content: accReasoning,
      });
    }

    callbacks.onDeltaBatch(batch);
  };

  const scheduleDeltaFlush = () => {
    if (rafHandle !== null) return;
    rafHandle = scheduleFrame(() => {
      rafHandle = null;
      flushDeltasNow();
    });
  };

  const run = async () => {
    let attempt = 0;
    let finished = false;

    try {
      while (!controller.signal.aborted && !finished) {
        const headers = new Headers({
          Accept: 'text/event-stream',
        });
        const token = getAuthToken();
        if (token) {
          headers.set('Authorization', `Bearer ${token}`);
        }

        let url = `/api/messages/${encodeURIComponent(messageId)}/stream`;
        if (lastEventId) {
          headers.set('Last-Event-ID', lastEventId);
          url += `?last_event_id=${encodeURIComponent(lastEventId)}`;
        }

        try {
          const response = await fetch(url, {
            method: 'GET',
            headers,
            signal: controller.signal,
          });

          if (!response.ok) {
            // Non-retryable client errors (401/403/404)
            if (response.status >= 400 && response.status < 500) {
              flushDeltasNow();
              clearStreamCheckpoint(messageId);
              callbacks.onError?.({
                status: 'error',
                message: `流连接失败 (HTTP ${response.status})`,
              });
              finished = true;
              break;
            }
            throw new Error(`HTTP ${response.status}`);
          }

          if (!response.body) {
            throw new Error('Response body is not readable');
          }

          // Reset retry counter after successful connection
          attempt = 0;
          const reader = response.body.getReader();
          const decoder = new TextDecoder('utf-8');
          const parser = new SSEParser();

          const handleParsedEvents = (events: ParsedSSEEvent[]) => {
            for (const ev of events) {
              if (ev.id) {
                lastEventId = ev.id;
              }

              let parsedData: unknown = null;
              if (ev.data) {
                try {
                  parsedData = JSON.parse(ev.data);
                } catch {
                  parsedData = ev.data;
                }
              }

              switch (ev.event) {
                case 'reasoning_delta': {
                  const delta =
                    typeof parsedData === 'object' &&
                    parsedData !== null &&
                    'delta' in parsedData
                      ? String((parsedData as SSEDeltaPayload).delta ?? '')
                      : '';
                  if (delta) {
                    if (needsFullReplayReset) {
                      accContent = '';
                      accReasoning = '';
                      pendingContentDelta = '';
                      pendingReasoningDelta = '';
                      pendingReset = true;
                      needsFullReplayReset = false;
                    }
                    accReasoning += delta;
                    pendingReasoningDelta += delta;
                    scheduleDeltaFlush();
                  }
                  break;
                }

                case 'content_delta': {
                  const delta =
                    typeof parsedData === 'object' &&
                    parsedData !== null &&
                    'delta' in parsedData
                      ? String((parsedData as SSEDeltaPayload).delta ?? '')
                      : '';
                  if (delta) {
                    if (needsFullReplayReset) {
                      accContent = '';
                      accReasoning = '';
                      pendingContentDelta = '';
                      pendingReasoningDelta = '';
                      pendingReset = true;
                      needsFullReplayReset = false;
                    }
                    accContent += delta;
                    pendingContentDelta += delta;
                    scheduleDeltaFlush();
                  }
                  break;
                }

                case 'snapshot': {
                  flushDeltasNow();
                  needsFullReplayReset = false;
                  const snap = parsedData as SSESnapshotPayload;
                  if (snap && typeof snap === 'object') {
                    accContent = snap.content ?? '';
                    accReasoning = snap.reasoning_content ?? '';
                    callbacks.onSnapshot?.(snap);
                  }
                  break;
                }

                case 'artifact_meta': {
                  flushDeltasNow();
                  if (parsedData && typeof parsedData === 'object') {
                    callbacks.onArtifactMeta?.(parsedData as SSEArtifactMetaPayload);
                  }
                  break;
                }

                case 'tool_call': {
                  flushDeltasNow();
                  callbacks.onToolCall?.(parsedData);
                  break;
                }

                case 'tool_result': {
                  flushDeltasNow();
                  callbacks.onToolResult?.(parsedData);
                  break;
                }

                case 'done': {
                  flushDeltasNow();
                  clearStreamCheckpoint(messageId);
                  callbacks.onDone?.(
                    (parsedData as SSEDonePayload) ?? { status: 'completed', usage: null },
                  );
                  finished = true;
                  break;
                }

                case 'canceled': {
                  flushDeltasNow();
                  clearStreamCheckpoint(messageId);
                  callbacks.onCanceled?.(
                    (parsedData as SSECanceledPayload) ?? { status: 'canceled' },
                  );
                  finished = true;
                  break;
                }

                case 'error': {
                  flushDeltasNow();
                  clearStreamCheckpoint(messageId);
                  const errPayload = parsedData as SSEErrorPayload | null;
                  callbacks.onError?.({
                    status: 'error',
                    message: errPayload?.message || '生成失败',
                  });
                  finished = true;
                  break;
                }

                default:
                  break;
              }

              if (TERMINAL_EVENTS.has(ev.event)) {
                finished = true;
                break;
              }
            }
          };

          while (!controller.signal.aborted && !finished) {
            const { value, done } = await reader.read();
            if (done) {
              const tail = decoder.decode();
              if (tail) {
                handleParsedEvents(parser.feed(tail));
              }
              handleParsedEvents(parser.flush());
              break;
            }
            const chunkText = decoder.decode(value, { stream: true });
            if (chunkText) {
              handleParsedEvents(parser.feed(chunkText));
            }
          }

          if (finished) {
            await reader.cancel().catch(() => {});
            break;
          }

          // Stream closed unexpectedly without terminal event -> retry with Last-Event-ID
          if (!controller.signal.aborted) {
            flushDeltasNow();
            throw new Error('SSE stream ended prematurely');
          }
        } catch (err) {
          if (controller.signal.aborted) {
            break;
          }
          attempt += 1;
          if (attempt > maxRetries) {
            flushDeltasNow();
            callbacks.onError?.({
              status: 'error',
              message:
                err instanceof Error ? `连接中断：${err.message}` : '连接中断，请刷新重试',
            });
            finished = true;
            break;
          }
          const delay = Math.min(baseRetryDelayMs * 2 ** (attempt - 1), 8000);
          try {
            await sleep(delay, controller.signal);
          } catch {
            break;
          }
        }
      }
    } finally {
      if (rafHandle) {
        rafHandle.cancel();
        rafHandle = null;
      }
      callbacks.onClose?.();
    }
  };

  void run();
  return controller;
}
