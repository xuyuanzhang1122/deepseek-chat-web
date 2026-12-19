import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { ToolCallPanel, normalizeToolFiles } from '../components/ToolCallPanel';
import type { ToolCallRecord, ToolResultRecord } from '../types/api';

// Shapes copied from backend stream_manager tool_calls_acc / tool_results_acc
// and sandbox tools.py results (files as {path} objects for list/write/run).
const calls = [
  { id: 'call_a', name: 'write_file', arguments: '{"path": "data.csv", "content": "a,b"}', round: 0, status: 'ok' },
  { id: 'call_b', name: 'run_python', arguments: '{"code": "print(sum(range(10)))"}', round: 0, status: 'ok' },
  { id: 'call_c', name: 'list_files', arguments: '{}', round: 1, status: 'ok' },
  { id: 'call_d', name: 'run_shell', arguments: '{"command": "sleep 99"}', round: 1, status: 'error' },
] as ToolCallRecord[];

const results = [
  {
    tool_call_id: 'call_a',
    name: 'write_file',
    ok: true,
    result: { ok: true, path: 'data.csv', bytes: 3, files: [{ path: 'data.csv' }] },
    duration_ms: 3,
    round: 0,
    files: [{ path: 'data.csv' }],
  },
  {
    tool_call_id: 'call_b',
    name: 'run_python',
    ok: true,
    result: { ok: true, exit_code: 0, stdout: '45\n', stderr: '', duration_ms: 210, files: [{ path: 'plot.svg' }] },
    duration_ms: 212,
    round: 0,
    stdout: '45\n',
    stderr: '',
    exit_code: 0,
    files: [{ path: 'plot.svg' }],
  },
  {
    tool_call_id: 'call_c',
    name: 'list_files',
    ok: true,
    result: {
      ok: true,
      files: [
        { path: 'data.csv', size: 3, is_dir: false },
        { path: 'out/', size: 0, is_dir: true },
      ],
      cwd: '.',
    },
    duration_ms: 1,
    round: 1,
    files: [
      { path: 'data.csv', size: 3, is_dir: false },
      { path: 'out/', size: 0, is_dir: true },
    ],
  },
  {
    tool_call_id: 'call_d',
    name: 'run_shell',
    ok: false,
    result: { ok: false, exit_code: 124, stdout: '', stderr: 'Execution timed out after 30s', timed_out: true },
    duration_ms: 30010,
    round: 1,
    stdout: '',
    stderr: 'Execution timed out after 30s',
    exit_code: 124,
    timed_out: true,
  },
] as unknown as ToolResultRecord[];

describe('ToolCallPanel with backend payload shapes', () => {
  it('renders every step, object-shaped files, and failures', async () => {
    const user = userEvent.setup();
    render(<ToolCallPanel sessionId="sess-1" toolCalls={calls} toolResults={results} />);
    expect(screen.getByText('写入文件')).toBeInTheDocument();
    expect(screen.getByText('运行 Python')).toBeInTheDocument();
    expect(screen.getByText('列出文件')).toBeInTheDocument();
    expect(screen.getByText('运行 Shell')).toBeInTheDocument();
    expect(screen.getAllByText('成功')).toHaveLength(3);
    expect(screen.getByText('失败')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /运行 Python/ }));
    expect(screen.getByText('45')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /plot\.svg/ })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /列出文件/ }));
    expect(screen.getByRole('button', { name: /data\.csv/ })).toBeInTheDocument();
    expect(screen.queryByText('[object Object]')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /运行 Shell/ }));
    expect(screen.getByText('Execution timed out after 30s')).toBeInTheDocument();
    expect(screen.getByText(/退出码 124/)).toBeInTheDocument();
  });

  it('shows a running step before its result arrives and tolerates OpenAI-shaped calls', () => {
    render(
      <ToolCallPanel
        sessionId="s"
        toolCalls={[
          { id: 'x1', name: 'run_python', arguments: '{}', status: 'running' },
          { id: 'x2', function: { name: 'read_file', arguments: '{"path":"a.txt"}' } } as unknown as ToolCallRecord,
        ]}
        toolResults={[]}
      />,
    );
    expect(screen.getByText('运行中')).toBeInTheDocument();
    expect(screen.getByText('读取文件')).toBeInTheDocument();
  });

  it('normalizes file references', () => {
    expect(normalizeToolFiles(['a.txt', { path: 'b.txt' }, { path: 'd/', is_dir: true }, 3])).toEqual([
      'a.txt',
      'b.txt',
    ]);
  });
});
