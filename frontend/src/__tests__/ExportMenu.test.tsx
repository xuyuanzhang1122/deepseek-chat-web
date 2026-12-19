import { ConfigProvider } from '@lobehub/ui';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { motion } from 'motion/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as apiClient from '../api/client';
import { ExportMenu } from '../components/ExportMenu';
import type { ExportFormat } from '../types/api';

describe('ExportMenu', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  const formats: Array<{ format: ExportFormat; label: string }> = [
    { format: 'md', label: 'Markdown (.md)' },
    { format: 'docx', label: 'Word (.docx)' },
    { format: 'pdf', label: 'PDF (.pdf)' },
    { format: 'xlsx', label: 'Excel (.xlsx)' },
  ];

  it.each(formats)(
    'triggers exportApi.exportContent and downloads file for $format',
    async ({ format, label }) => {
      const fakeBlob = new Blob(['test-data'], { type: 'application/octet-stream' });
      const exportSpy = vi.spyOn(apiClient.exportApi, 'exportContent').mockResolvedValue({
        blob: fakeBlob,
        filename: `chat.${format}`,
        contentType: 'application/octet-stream',
      });
      const downloadSpy = vi
        .spyOn(apiClient, 'triggerBlobDownload')
        .mockImplementation(() => {});

      render(
        <ConfigProvider motion={motion}>
          <ExportMenu id="sess-1" scope="session" />
        </ConfigProvider>,
      );

      const trigger = screen.getByRole('button', { name: '导出对话' });
      fireEvent.click(trigger);

      const menuItem = await screen.findByText(label);
      fireEvent.click(menuItem);

      await waitFor(() => {
        expect(exportSpy).toHaveBeenCalledWith({
          scope: 'session',
          id: 'sess-1',
          format,
        });
      });

      expect(downloadSpy).toHaveBeenCalledWith(fakeBlob, `chat.${format}`);
    },
  );

  it('reports errors via onError when export fails', async () => {
    vi.spyOn(apiClient.exportApi, 'exportContent').mockRejectedValue(
      new apiClient.ApiError(500, '导出服务暂时不可用'),
    );
    const onError = vi.fn();

    render(
      <ConfigProvider motion={motion}>
        <ExportMenu id="msg-99" scope="message" onError={onError} />
      </ConfigProvider>,
    );

    fireEvent.click(screen.getByRole('button', { name: '导出此回复' }));
    const pdfItem = await screen.findByText('PDF (.pdf)');
    fireEvent.click(pdfItem);

    await waitFor(() => {
      expect(onError).toHaveBeenCalledWith('导出服务暂时不可用');
    });
  });
});
