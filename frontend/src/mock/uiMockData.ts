import type { MessageResponse, SessionResponse, UserResponse } from '../types/api';

export const MOCK_USER: UserResponse = {
  id: 'user-mock-1',
  username: 'preview_user',
  email: 'preview@example.com',
  has_custom_api_key: false,
  settings_json: {
    theme: 'light',
    default_model: 'deepseek-flash',
    default_thinking: true,
    default_reasoning_effort: 'high',
  },
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-18T00:00:00Z',
};

export const MOCK_SESSIONS: SessionResponse[] = [
  {
    id: 'sess-1',
    user_id: MOCK_USER.id,
    title: '长文本排版与按钮检查',
    model: 'deepseek-flash',
    thinking_enabled: true,
    reasoning_effort: 'high',
    system_prompt: null,
    created_at: '2026-12-18T08:00:00Z',
    updated_at: '2026-12-18T09:00:00Z',
  },
  {
    id: 'sess-2',
    user_id: MOCK_USER.id,
    title: '周报模板草稿',
    model: 'deepseek-v4-pro',
    thinking_enabled: false,
    reasoning_effort: 'high',
    system_prompt: null,
    created_at: '2026-12-17T08:00:00Z',
    updated_at: '2026-12-17T09:00:00Z',
  },
];

const longZh =
  '这是一段故意写得很长的中文回复，用来检查消息操作栏是否会压住换行后的正文。' +
  '重新生成、复制和导出按钮必须完整落在正文下方，而不是叠在最后一行文字上面。' +
  '同时验证侧边栏、设置弹层和手机抽屉在不同宽度下不会出现重叠或原生未样式化控件。';

export const MOCK_MESSAGES: MessageResponse[] = [
  {
    id: 'msg-u1',
    session_id: 'sess-1',
    user_id: MOCK_USER.id,
    role: 'user',
    content:
      '请用较长的中文段落说明如何设计对话页消息操作区，并给出可执行的检查清单。附件稍后补。',
    reasoning_content: '',
    status: 'completed',
    model: null,
    error_message: null,
    attachments_json: [
      {
        id: 'file-1',
        filename: 'layout-notes.png',
        mime_type: 'image/png',
        size_bytes: 12000,
        kind: 'image',
        parse_status: 'ready',
      },
    ],
    tool_calls: null,
    tool_results: null,
    token_usage: null,
    created_at: '2026-12-18T08:01:00Z',
    updated_at: '2026-12-18T08:01:00Z',
  },
  {
    id: 'msg-a1',
    session_id: 'sess-1',
    user_id: MOCK_USER.id,
    role: 'assistant',
    content: [
      longZh,
      '',
      '检查清单：',
      '1. 操作按钮在正文流式结束后出现在下方；',
      '2. 窄屏下按钮自动换行，不覆盖文字；',
      '3. 设置弹层不透明，标题只出现一次；',
      '4. 手机端侧栏以抽屉打开，不挤占主栏。',
      '',
      '补充说明：主流对话产品会把 composer 固定在底部，消息列居中，动作区跟随消息高度增长。',
    ].join('\n'),
    reasoning_content: '先确认用户关心的是布局重叠，而不是模型能力。\n再组织成长段落与清单，便于截图验收。',
    status: 'completed',
    model: 'deepseek-flash',
    error_message: null,
    attachments_json: [],
    tool_calls: null,
    tool_results: null,
    token_usage: { prompt_tokens: 120, completion_tokens: 260 },
    created_at: '2026-12-18T08:01:05Z',
    updated_at: '2026-12-18T08:01:20Z',
  },
  {
    id: 'msg-u2',
    session_id: 'sess-1',
    user_id: MOCK_USER.id,
    role: 'user',
    content: '把 1 到 100 的平方和算出来，并把结果写到 result.csv',
    reasoning_content: '',
    status: 'completed',
    model: null,
    error_message: null,
    attachments_json: [],
    tool_calls: null,
    tool_results: null,
    token_usage: null,
    created_at: '2026-12-19T12:00:00Z',
    updated_at: '2026-12-19T12:00:00Z',
  },
  {
    id: 'msg-a2',
    session_id: 'sess-1',
    user_id: MOCK_USER.id,
    role: 'assistant',
    content: '已在沙盒中计算：1 到 100 的平方和是 **338350**，结果已写入 `result.csv`，可以在上方工具步骤里下载。',
    reasoning_content: '',
    status: 'completed',
    model: 'deepseek-flash',
    error_message: null,
    attachments_json: [],
    tool_calls: [
      { id: 'call_mock_1', name: 'run_python', arguments: '{"code": "print(sum(i*i for i in range(1, 101)))"}', round: 0, status: 'ok' },
      { id: 'call_mock_2', name: 'write_file', arguments: '{"path": "result.csv", "content": "n,sum_of_squares\n100,338350\n"}', round: 1, status: 'ok' },
      { id: 'call_mock_3', name: 'list_files', arguments: '{}', round: 1, status: 'ok' },
      { id: 'call_mock_4', name: 'run_shell', arguments: '{"command": "sleep 120"}', round: 2, status: 'error' },
    ],
    tool_results: [
      {
        tool_call_id: 'call_mock_1',
        name: 'run_python',
        ok: true,
        result: { ok: true, exit_code: 0, stdout: '338350\n', stderr: '', duration_ms: 184 },
        stdout: '338350\n',
        stderr: '',
        exit_code: 0,
        duration_ms: 186,
        round: 0,
      },
      {
        tool_call_id: 'call_mock_2',
        name: 'write_file',
        ok: true,
        result: { ok: true, path: 'result.csv', bytes: 26, files: [{ path: 'result.csv' }] },
        files: [{ path: 'result.csv' }],
        duration_ms: 4,
        round: 1,
      },
      {
        tool_call_id: 'call_mock_3',
        name: 'list_files',
        ok: true,
        result: { ok: true, files: [{ path: 'result.csv', size: 26, is_dir: false }], cwd: '.' },
        files: [{ path: 'result.csv', size: 26, is_dir: false }],
        duration_ms: 2,
        round: 1,
      },
      {
        tool_call_id: 'call_mock_4',
        name: 'run_shell',
        ok: false,
        result: { ok: false, exit_code: 124, stdout: '', stderr: 'Execution timed out after 30s', timed_out: true },
        stdout: '',
        stderr: 'Execution timed out after 30s',
        exit_code: 124,
        timed_out: true,
        duration_ms: 30042,
        round: 2,
      },
    ],
    token_usage: { prompt_tokens: 420, completion_tokens: 96 },
    created_at: '2026-12-19T12:00:02Z',
    updated_at: '2026-12-19T12:00:40Z',
  },
];

/** The fake preview is a development-only tool; production builds always ignore it. */
export function isUiMockAllowed(): boolean {
  return import.meta.env.DEV === true;
}

export function isUiMockEnabled(): boolean {
  if (!isUiMockAllowed()) return false;
  if (typeof window === 'undefined') return false;
  try {
    const params = new URLSearchParams(window.location.search);
    if (params.get('ui_mock') === '1') return true;
    if (params.get('ui_mock') === 'login') return true;
  } catch {
    // ignore
  }
  return import.meta.env.VITE_UI_MOCK === 'true';
}

export function uiMockMode(): 'chat' | 'login' | null {
  if (!isUiMockAllowed()) return null;
  if (typeof window === 'undefined') return null;
  try {
    const params = new URLSearchParams(window.location.search);
    if (params.get('ui_mock') === 'login') return 'login';
    if (params.get('ui_mock') === '1' || import.meta.env.VITE_UI_MOCK === 'true') return 'chat';
  } catch {
    // ignore
  }
  return null;
}
