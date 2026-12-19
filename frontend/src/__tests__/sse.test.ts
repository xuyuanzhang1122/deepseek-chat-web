import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAuthToken } from '../api/client';
import {
  SSEParser,
  clearStreamCheckpoint,
  getStreamCheckpoint,
  saveStreamCheckpoint,
  startResumableMessageStream,
} from '../api/sse';

function makeStreamResponse(chunks: string[], status = 200): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });

  return new Response(stream, {
    status,
    headers: { 'Content-Type': 'text/event-stream' },
  });
}

describe('SSEParser', () => {
  it('parses chunked SSE frames across split boundaries, CRLF, comments, and multiline data', () => {
    const parser = new SSEParser();

    // Split right in the middle of event/data and across \r\n
    const part1 = parser.feed(': keepalive\r\nid: 10-0\r\nevent: content_del');
    expect(part1).toEqual([]);

    const part2 = parser.feed('ta\r\ndata: {"delta":"Hel"}\r\n\r\nid: 11-0\nevent: content_delta\n');
    expect(part2).toEqual([
      {
        id: '10-0',
        event: 'content_delta',
        data: '{"delta":"Hel"}',
      },
    ]);

    const part3 = parser.feed('data: line1\ndata: line2\n\n');
    expect(part3).toEqual([
      {
        id: '11-0',
        event: 'content_delta',
        data: 'line1\nline2',
      },
    ]);
  });

  it('flushes trailing buffered event without final blank line', () => {
    const parser = new SSEParser();
    expect(parser.feed('id: 1-0\nevent: done\ndata: {"status":"completed"}')).toEqual([]);
    const flushed = parser.flush();
    expect(flushed).toEqual([
      {
        id: '1-0',
        event: 'done',
        data: '{"status":"completed"}',
      },
    ]);
  });
});

describe('startResumableMessageStream', () => {
  const originalFetch = globalThis.fetch;
  let rafQueue: FrameRequestCallback[] = [];

  beforeEach(() => {
    rafQueue = [];
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => {
      rafQueue.push(cb);
      return rafQueue.length;
    });
    vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => {});
    setAuthToken('test-jwt-token');
    sessionStorage.clear();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    setAuthToken(null);
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('batches content & reasoning deltas via rAF and handles terminal done event', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      makeStreamResponse([
        'id: 1-0\nevent: reasoning_delta\ndata: {"delta":"Think "}\n\n',
        'id: 2-0\nevent: reasoning_delta\ndata: {"delta":"more"}\n\n',
        'id: 3-0\nevent: content_delta\ndata: {"delta":"Hello "}\n\n',
        'id: 4-0\nevent: content_delta\ndata: {"delta":"world"}\n\n',
        'id: 5-0\nevent: done\ndata: {"status":"completed","usage":{"total_tokens":42}}\n\n',
      ]),
    );
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const batches: Array<{ contentDelta: string; reasoningDelta: string }> = [];
    let donePayload: unknown = null;
    let closed = false;

    await new Promise<void>((resolve) => {
      startResumableMessageStream({
        messageId: 'msg-1',
        callbacks: {
          onDeltaBatch: (b) => {
            batches.push({ contentDelta: b.contentDelta, reasoningDelta: b.reasoningDelta });
          },
          onDone: (payload) => {
            donePayload = payload;
          },
          onClose: () => {
            closed = true;
            resolve();
          },
        },
      });
    });

    expect(closed).toBe(true);
    expect(donePayload).toEqual({ status: 'completed', usage: { total_tokens: 42 } });
    // All 4 deltas arrived before terminal done flush, so they were batched cleanly
    const combinedContent = batches.map((b) => b.contentDelta).join('');
    const combinedReasoning = batches.map((b) => b.reasoningDelta).join('');
    expect(combinedContent).toBe('Hello world');
    expect(combinedReasoning).toBe('Think more');
    // Checkpoint cleared on terminal done
    expect(getStreamCheckpoint('msg-1')).toBeNull();
    // Authorization header sent
    const [reqUrl, reqInit] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(reqUrl).toBe('/api/messages/msg-1/stream');
    expect((reqInit.headers as Headers).get('Authorization')).toBe('Bearer test-jwt-token');
  });

  it('sends Last-Event-ID header and ?last_event_id= query param on resume and replays missed events', async () => {
    saveStreamCheckpoint('msg-resume', {
      lastEventId: '100-0',
      content: 'Part1 ',
      reasoning_content: '',
    });

    const fetchMock = vi
      .fn()
      // First call ends prematurely after sending event 101-0
      .mockResolvedValueOnce(
        makeStreamResponse(['id: 101-0\nevent: content_delta\ndata: {"delta":"Part2 "}\n\n']),
      )
      // Second call resumes from 101-0 and finishes with done
      .mockResolvedValueOnce(
        makeStreamResponse([
          'id: 102-0\nevent: content_delta\ndata: {"delta":"Part3"}\n\n',
          'id: 103-0\nevent: done\ndata: {"status":"completed","usage":null}\n\n',
        ]),
      );
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const deltas: string[] = [];

    await new Promise<void>((resolve) => {
      startResumableMessageStream({
        messageId: 'msg-resume',
        baseRetryDelayMs: 5,
        callbacks: {
          onDeltaBatch: (b) => deltas.push(b.contentDelta),
          onClose: () => resolve(),
        },
      });
    });

    expect(fetchMock).toHaveBeenCalledTimes(2);

    const [firstUrl, firstInit] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(firstUrl).toBe('/api/messages/msg-resume/stream?last_event_id=100-0');
    expect((firstInit.headers as Headers).get('Last-Event-ID')).toBe('100-0');

    const [secondUrl, secondInit] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(secondUrl).toBe('/api/messages/msg-resume/stream?last_event_id=101-0');
    expect((secondInit.headers as Headers).get('Last-Event-ID')).toBe('101-0');

    expect(deltas.join('')).toBe('Part2 Part3');
    clearStreamCheckpoint('msg-resume');
  });

  it('handles terminal canceled and error events cleanly', async () => {
    const fetchCanceled = vi.fn().mockResolvedValue(
      makeStreamResponse(['id: 2-0\nevent: canceled\ndata: {"status":"canceled"}\n\n']),
    );
    globalThis.fetch = fetchCanceled as unknown as typeof fetch;

    const onCanceled = vi.fn();
    await new Promise<void>((resolve) => {
      startResumableMessageStream({
        messageId: 'msg-cancel',
        callbacks: {
          onDeltaBatch: vi.fn(),
          onCanceled,
          onClose: () => resolve(),
        },
      });
    });
    expect(onCanceled).toHaveBeenCalledWith({ status: 'canceled' });

    const fetchError = vi.fn().mockResolvedValue(
      makeStreamResponse(['id: 3-0\nevent: error\ndata: {"status":"error","message":"Upstream 500"}\n\n']),
    );
    globalThis.fetch = fetchError as unknown as typeof fetch;

    const onError = vi.fn();
    await new Promise<void>((resolve) => {
      startResumableMessageStream({
        messageId: 'msg-err',
        callbacks: {
          onDeltaBatch: vi.fn(),
          onError,
          onClose: () => resolve(),
        },
      });
    });
    expect(onError).toHaveBeenCalledWith({ status: 'error', message: 'Upstream 500' });
  });

  it('aborts cleanly via returned AbortController without calling onError', async () => {
    const fetchMock = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          reject(new DOMException('Aborted', 'AbortError'));
        });
      });
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const onError = vi.fn();

    await new Promise<void>((resolve) => {
      const controller = startResumableMessageStream({
        messageId: 'msg-abort',
        callbacks: {
          onDeltaBatch: vi.fn(),
          onError,
          onClose: () => resolve(),
        },
      });
      setTimeout(() => controller.abort(), 10);
    });

    expect(onError).not.toHaveBeenCalled();
  });
});
