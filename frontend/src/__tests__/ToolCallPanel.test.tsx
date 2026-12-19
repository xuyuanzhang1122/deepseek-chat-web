import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { ToolCallPanel } from '../components/ToolCallPanel';

describe('ToolCallPanel', () => {
  it('renders expandable tool steps with stdout', async () => {
    const user = userEvent.setup();
    render(
      <ToolCallPanel
        sessionId="sess-1"
        toolCalls={[
          {
            id: 'call_1',
            name: 'run_python',
            arguments: '{"code":"print(1)"}',
            status: 'ok',
          },
        ]}
        toolResults={[
          {
            tool_call_id: 'call_1',
            name: 'run_python',
            ok: true,
            stdout: '1\n',
            duration_ms: 12,
          },
        ]}
      />,
    );

    expect(screen.getByText('工具执行')).toBeInTheDocument();
    expect(screen.getByText('运行 Python')).toBeInTheDocument();
    expect(screen.getByText('成功')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /运行 Python/i }));
    expect(screen.getByText('print(1)')).toBeInTheDocument();
    expect(screen.getByText('1')).toBeInTheDocument();
  });
});
