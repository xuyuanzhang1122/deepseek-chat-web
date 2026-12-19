import { Flexbox, Tag, Text, cssVar } from '@lobehub/ui';
import {
  ChevronDown,
  ChevronRight,
  Download,
  Terminal,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import { getAuthToken } from '../api/client';
import type { ToolCallRecord, ToolResultRecord } from '../types/api';

const TOOL_LABELS: Record<string, string> = {
  run_python: '运行 Python',
  run_shell: '运行 Shell',
  list_files: '列出文件',
  read_file: '读取文件',
  write_file: '写入文件',
};

function labelFor(name: string): string {
  return TOOL_LABELS[name] || name || '工具调用';
}

function formatArgs(name: string, raw: unknown): string {
  let args: Record<string, unknown> = {};
  if (typeof raw === 'string') {
    try {
      const parsed = JSON.parse(raw) as unknown;
      if (parsed && typeof parsed === 'object') args = parsed as Record<string, unknown>;
      else return raw;
    } catch {
      return raw;
    }
  } else if (raw && typeof raw === 'object') {
    args = raw as Record<string, unknown>;
  }
  if (name === 'run_python' && typeof args.code === 'string') return args.code;
  if (name === 'run_shell' && typeof args.command === 'string') return args.command;
  if (name === 'read_file' || name === 'list_files') return String(args.path ?? '.');
  if (name === 'write_file') {
    const path = String(args.path ?? '');
    const content = typeof args.content === 'string' ? args.content : '';
    return path + (content ? '\n' + content.slice(0, 400) : '');
  }
  try {
    return JSON.stringify(args, null, 2);
  } catch {
    return String(raw ?? '');
  }
}

function StatusTag({
  status,
  ok,
}: {
  status?: string | null;
  ok?: boolean | null;
}) {
  if (status === 'running') {
    return (
      <Tag size="small" color="blue">
        运行中
      </Tag>
    );
  }
  if (ok === false || status === 'error') {
    return (
      <Tag size="small" color="red">
        失败
      </Tag>
    );
  }
  if (ok === true || status === 'ok' || status === 'completed') {
    return (
      <Tag size="small" color="green">
        成功
      </Tag>
    );
  }
  return (
    <Tag size="small" color="gray">
      待执行
    </Tag>
  );
}

async function downloadWorkspaceFile(sessionId: string, relativePath: string) {
  const token = getAuthToken();
  const url = `/api/sessions/${encodeURIComponent(sessionId)}/workspace/file?path=${encodeURIComponent(relativePath)}`;
  const resp = await fetch(url, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!resp.ok) throw new Error('下载失败');
  const blob = await resp.blob();
  const objectUrl = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = objectUrl;
  a.download = relativePath.split('/').pop() || 'file';
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(objectUrl);
}

/** Backend emits files as strings (older) or {path,size,is_dir} (list_files / current). */
export function normalizeToolFiles(files: unknown): string[] {
  if (!Array.isArray(files)) return [];
  const out: string[] = [];
  for (const f of files) {
    if (typeof f === 'string') {
      if (f && !f.endsWith('/')) out.push(f);
    } else if (f && typeof f === 'object') {
      const rec = f as { path?: unknown; is_dir?: unknown };
      if (typeof rec.path === 'string' && rec.path && !rec.is_dir && !rec.path.endsWith('/')) {
        out.push(rec.path);
      }
    }
  }
  return Array.from(new Set(out));
}

/** Stored calls are {id,name,arguments}; tolerate raw OpenAI shape {id,function:{name,arguments}}. */
export function normalizeToolCall(raw: unknown, idx: number): ToolCallRecord {
  const rec = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
  const fn = (rec.function && typeof rec.function === 'object' ? rec.function : {}) as Record<
    string,
    unknown
  >;
  return {
    id: typeof rec.id === 'string' && rec.id ? rec.id : `tool-${idx}`,
    name: String(rec.name ?? fn.name ?? ''),
    arguments: (rec.arguments ?? fn.arguments ?? '') as ToolCallRecord['arguments'],
    round: typeof rec.round === 'number' ? rec.round : undefined,
    status: typeof rec.status === 'string' ? rec.status : null,
  };
}

function ToolStep({
  call,
  result,
  sessionId,
}: {
  call: ToolCallRecord;
  result?: ToolResultRecord | null;
  sessionId?: string | null;
}) {
  const [open, setOpen] = useState(false);
  const name = call.name || result?.name || '';
  const argsText = useMemo(() => formatArgs(name, call.arguments), [name, call.arguments]);
  const ok = result ? Boolean(result.ok) : call.status === 'ok' ? true : call.status === 'error' ? false : null;
  const status = call.status === 'running' && !result ? 'running' : call.status;
  const stdout = result?.stdout ?? (result?.result as { stdout?: string } | undefined)?.stdout;
  const stderr = result?.stderr ?? (result?.result as { stderr?: string } | undefined)?.stderr;
  const files = normalizeToolFiles(
    result?.files ?? (result?.result as { files?: unknown } | undefined)?.files,
  );
  const nested = (result?.result ?? undefined) as Record<string, unknown> | undefined;
  const errorText =
    result?.error ?? (typeof nested?.error === 'string' ? (nested.error as string) : undefined);
  const readContent =
    name === 'read_file' && typeof nested?.content === 'string' ? (nested.content as string) : undefined;
  const exitCode = result?.exit_code ?? (typeof nested?.exit_code === 'number' ? nested.exit_code : undefined);

  return (
    <Flexbox
      style={{
        borderRadius: 10,
        border: `1px solid ${cssVar.colorBorderSecondary}`,
        background: cssVar.colorFillQuaternary,
        overflow: 'hidden',
      }}
    >
      <button
        aria-expanded={open}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          width: '100%',
          padding: '8px 12px',
          border: 'none',
          background: 'transparent',
          cursor: 'pointer',
          color: cssVar.colorTextSecondary,
          fontSize: 12,
          fontWeight: 500,
          textAlign: 'left',
        }}
        type="button"
        onClick={() => setOpen((v) => !v)}
      >
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        <Terminal size={14} />
        <span style={{ flex: 1, minWidth: 0 }}>{labelFor(name)}</span>
        <StatusTag status={status} ok={ok} />
        {typeof result?.duration_ms === 'number' && (
          <Text type="secondary" style={{ fontSize: 11 }}>
            {result.duration_ms}ms
          </Text>
        )}
      </button>

      {open && (
        <Flexbox
          gap={8}
          style={{
            padding: '8px 12px 12px',
            borderTop: `1px solid ${cssVar.colorBorderSecondary}`,
          }}
        >
          <pre
            style={{
              margin: 0,
              padding: 10,
              borderRadius: 8,
              background: cssVar.colorBgContainer,
              border: `1px solid ${cssVar.colorBorderSecondary}`,
              fontSize: 12,
              lineHeight: 1.5,
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-word',
              maxHeight: 220,
              overflow: 'auto',
            }}
          >
            {argsText || '(无参数)'}
          </pre>
          {typeof exitCode === 'number' && exitCode !== 0 ? (
            <Text type="secondary" style={{ fontSize: 11 }}>
              退出码 {exitCode}
              {result?.timed_out ? '（超时）' : ''}
            </Text>
          ) : null}
          {readContent ? (
            <pre
              style={{
                margin: 0,
                padding: 10,
                borderRadius: 8,
                background: cssVar.colorBgContainer,
                fontSize: 12,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
                maxHeight: 180,
                overflow: 'auto',
              }}
            >
              {readContent}
            </pre>
          ) : null}
          {stdout ? (
            <pre
              style={{
                margin: 0,
                padding: 10,
                borderRadius: 8,
                background: cssVar.colorBgContainer,
                fontSize: 12,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
                maxHeight: 180,
                overflow: 'auto',
              }}
            >
              {stdout}
            </pre>
          ) : null}
          {stderr ? (
            <pre
              style={{
                margin: 0,
                padding: 10,
                borderRadius: 8,
                background: cssVar.colorBgContainer,
                color: cssVar.colorError,
                fontSize: 12,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
                maxHeight: 140,
                overflow: 'auto',
              }}
            >
              {stderr}
            </pre>
          ) : null}
          {errorText && errorText !== stderr ? (
            <pre
              style={{
                margin: 0,
                padding: 10,
                borderRadius: 8,
                background: cssVar.colorBgContainer,
                color: cssVar.colorError,
                fontSize: 12,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
              }}
            >
              {errorText}
            </pre>
          ) : null}
          {files.length > 0 && sessionId ? (
            <Flexbox gap={6}>
              {files.map((f) => (
                <button
                  key={f}
                  type="button"
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    border: 'none',
                    background: 'transparent',
                    color: cssVar.colorPrimary,
                    cursor: 'pointer',
                    fontSize: 12,
                    padding: 0,
                    width: 'fit-content',
                  }}
                  onClick={() => void downloadWorkspaceFile(sessionId, f)}
                >
                  <Download size={14} />
                  {f}
                </button>
              ))}
            </Flexbox>
          ) : null}
        </Flexbox>
      )}
    </Flexbox>
  );
}

export function ToolCallPanel({
  toolCalls,
  toolResults,
  sessionId,
}: {
  toolCalls?: ToolCallRecord[] | null;
  toolResults?: ToolResultRecord[] | null;
  sessionId?: string | null;
}) {
  if (!toolCalls?.length && !toolResults?.length) return null;

  const resultsById = new Map<string, ToolResultRecord>();
  for (const r of toolResults || []) {
    const id = r.tool_call_id || r.id || '';
    if (id) resultsById.set(id, r);
  }

  const calls = toolCalls?.length
    ? toolCalls.map((c, i) => normalizeToolCall(c, i))
    : (toolResults || []).map((r) => ({
        id: r.tool_call_id || r.id || '',
        name: r.name || '',
        arguments: '',
        status: r.ok ? 'ok' : 'error',
      }));

  return (
    <Flexbox gap={8} style={{ width: '100%', minWidth: 0 }}>
      <Text type="secondary" style={{ fontSize: 12 }}>
        工具执行
      </Text>
      {calls.map((call, idx) => (
        <ToolStep
          key={call.id || `tool-${idx}`}
          call={call}
          result={resultsById.get(call.id) || null}
          sessionId={sessionId}
        />
      ))}
    </Flexbox>
  );
}
