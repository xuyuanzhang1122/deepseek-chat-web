import { ActionIcon, DropdownMenu, type DropdownItem, toast } from '@lobehub/ui';
import { Download, FileSpreadsheet, FileText, FileType2, Loader2 } from 'lucide-react';
import { useState } from 'react';
import { ApiError, exportApi, triggerBlobDownload } from '../api/client';
import type { ExportFormat } from '../types/api';

export interface ExportMenuProps {
  scope: 'session' | 'message';
  id: string;
  disabled?: boolean;
  title?: string;
  onError?: (message: string) => void;
}

const EXPORT_OPTIONS: Array<{
  format: ExportFormat;
  label: string;
  icon: typeof FileText;
}> = [
  { format: 'md', label: 'Markdown (.md)', icon: FileText },
  { format: 'docx', label: 'Word (.docx)', icon: FileType2 },
  { format: 'pdf', label: 'PDF (.pdf)', icon: FileText },
  { format: 'xlsx', label: 'Excel (.xlsx)', icon: FileSpreadsheet },
];

export function ExportMenu({
  scope,
  id,
  disabled = false,
  title,
  onError,
}: ExportMenuProps) {
  const [exportingFormat, setExportingFormat] = useState<ExportFormat | null>(null);

  const handleExport = async (format: ExportFormat) => {
    if (exportingFormat || disabled) return;
    setExportingFormat(format);
    try {
      const { blob, filename } = await exportApi.exportContent({
        scope,
        id,
        format,
      });
      triggerBlobDownload(blob, filename || `export.${format}`);
      try {
        toast.success(`已导出 ${format.toUpperCase()} 文件`);
      } catch {
        // Ignore toast errors when ToastHost is not mounted (e.g. isolated unit tests)
      }
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : '导出失败，请稍后重试';
      onError?.(msg);
      try {
        toast.error(`导出失败：${msg}`);
      } catch {
        // Ignore toast errors when ToastHost is not mounted
      }
    } finally {
      setExportingFormat(null);
    }
  };

  const items: DropdownItem[] = EXPORT_OPTIONS.map((opt) => ({
    key: opt.format,
    label: opt.label,
    icon: opt.icon,
    disabled: Boolean(exportingFormat) || disabled,
    onClick: () => {
      void handleExport(opt.format);
    },
  }));

  const defaultTitle = scope === 'session' ? '导出对话' : '导出此回复';

  return (
    <DropdownMenu items={items} placement="bottomRight">
      <ActionIcon
        aria-label={title || defaultTitle}
        disabled={disabled || Boolean(exportingFormat)}
        icon={exportingFormat ? Loader2 : Download}
        loading={Boolean(exportingFormat)}
        size="small"
        title={exportingFormat ? '正在导出...' : title || defaultTitle}
      />
    </DropdownMenu>
  );
}
