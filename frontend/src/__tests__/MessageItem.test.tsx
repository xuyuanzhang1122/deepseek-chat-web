import { ConfigProvider } from '@lobehub/ui';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { motion } from 'motion/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as apiClient from '../api/client';
import { MessageItem } from '../components/MessageItem';
import type { MessageResponse } from '../types/api';

function makeMessage(overrides: Partial<MessageResponse> = {}): MessageResponse {
  return {
    id: 'msg-1',
    session_id: 'sess-1',
    user_id: 'user-1',
    role: 'assistant',
    content: '普通回答内容',
    reasoning_content: '',
    status: 'completed',
    model: 'deepseek-flash',
    error_message: null,
    attachments_json: [],
    tool_calls: null,
    tool_results: null,
    token_usage: null,
    created_at: '2026-12-18T10:00:00Z',
    updated_at: '2026-12-18T10:00:05Z',
    ...overrides,
  };
}

describe('MessageItem', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders collapsible reasoning panel for assistant messages', () => {
    const msg = makeMessage({
      reasoning_content: '第一步：分析需求。\n第二步：组织答案。',
      content: '这是最终回答。',
    });

    render(
      <ConfigProvider motion={motion}>
        <MessageItem message={msg} />
      </ConfigProvider>,
    );

    const toggleBtn = screen.getByRole('button', { name: /思考过程/ });
    expect(toggleBtn).toBeInTheDocument();
    // Collapsed by default once completed
    expect(screen.queryByText(/第一步：分析需求/)).not.toBeInTheDocument();

    fireEvent.click(toggleBtn);
    expect(screen.getByText(/第一步：分析需求/)).toBeInTheDocument();

    fireEvent.click(toggleBtn);
    expect(screen.queryByText(/第一步：分析需求/)).not.toBeInTheDocument();
  });

  it('renders user attachments with parse status badges and authenticated image preview', async () => {
    const previewSpy = vi
      .spyOn(apiClient, 'getAuthenticatedPreviewUrl')
      .mockResolvedValue('blob:http://localhost/preview-img-1');
    const releaseSpy = vi
      .spyOn(apiClient, 'releaseAuthenticatedPreviewUrl')
      .mockImplementation(() => {});

    const userMsg = makeMessage({
      id: 'msg-user-1',
      role: 'user',
      content: '请帮我分析这些附件',
      attachments_json: [
        {
          id: 'file-img-1',
          filename: 'diagram.png',
          mime_type: 'image/png',
          size_bytes: 12345,
          kind: 'image',
          parse_status: 'ready',
        },
        {
          id: 'file-doc-2',
          filename: 'broken.docx',
          mime_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          size_bytes: 2048,
          kind: 'document',
          parse_status: 'failed',
        },
      ],
    });

    const { unmount } = render(
      <ConfigProvider motion={motion}>
        <MessageItem message={userMsg} />
      </ConfigProvider>,
    );

    expect(screen.getByText('diagram.png')).toBeInTheDocument();
    expect(screen.getByText('就绪')).toBeInTheDocument();
    expect(screen.getByText('broken.docx')).toBeInTheDocument();
    expect(screen.getByText('解析失败')).toBeInTheDocument();

    await waitFor(() => {
      const img = screen.getByAltText('diagram.png') as HTMLImageElement;
      expect(img.src).toBe('blob:http://localhost/preview-img-1');
    });
    expect(previewSpy).toHaveBeenCalledWith('file-img-1');

    unmount();
    expect(releaseSpy).toHaveBeenCalledWith('file-img-1');
  });

  it('renders inline interactive artifacts and ExportMenu on assistant messages', () => {
    const content = [
      '以下是为你生成的交互工具：',
      '```artifact-svg',
      '<!-- {"title": "流程图", "type": "svg"} -->',
      '<svg viewBox="0 0 100 40"><rect width="100" height="40" /></svg>',
      '```',
    ].join('\n');

    const msg = makeMessage({
      id: 'msg-art-1',
      content,
    });

    render(
      <ConfigProvider motion={motion}>
        <MessageItem message={msg} />
      </ConfigProvider>,
    );

    expect(screen.getByText('流程图')).toBeInTheDocument();
    expect(screen.getByText('SVG')).toBeInTheDocument();

    const iframe = screen.getByTestId('artifact-iframe-0') as HTMLIFrameElement;
    expect(iframe.getAttribute('sandbox')).toBe('allow-scripts');
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-same-origin');

    // Export menu trigger is present on completed assistant messages
    expect(screen.getByRole('button', { name: '导出此回复' })).toBeInTheDocument();
  });
});
