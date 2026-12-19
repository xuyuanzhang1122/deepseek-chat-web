import { ActionIcon, Button, Flexbox, Spin, Tag, Text, cssVar } from '@lobehub/ui';
import { SafeArea } from '@lobehub/ui/mobile';
import {
  FileCode2,
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  Paperclip,
  Send,
  Square,
  X,
} from 'lucide-react';
import {
  type ClipboardEvent,
  type DragEvent,
  type KeyboardEvent,
  useEffect,
  useRef,
  useState,
} from 'react';
import {
  ApiError,
  filesApi,
  getAuthenticatedPreviewUrl,
  releaseAuthenticatedPreviewUrl,
} from '../api/client';
import type { AttachmentResponse } from '../types/api';

function renderComposerFileIcon(attachment?: AttachmentResponse) {
  const iconStyle = { flexShrink: 0, color: cssVar.colorTextSecondary };
  if (!attachment) {
    return <FileText size={14} style={iconStyle} />;
  }
  if (attachment.kind === 'image' || attachment.mime_type.startsWith('image/')) {
    return <ImageIcon size={14} style={iconStyle} />;
  }
  if (attachment.kind === 'code') {
    return <FileCode2 size={14} style={iconStyle} />;
  }
  if (
    attachment.mime_type.includes('spreadsheet') ||
    attachment.mime_type.includes('excel') ||
    attachment.mime_type === 'text/csv'
  ) {
    return <FileSpreadsheet size={14} style={iconStyle} />;
  }
  return <FileText size={14} style={iconStyle} />;
}

interface PendingAttachment {
  localId: string;
  filename: string;
  uploading: boolean;
  error?: string;
  attachment?: AttachmentResponse;
  previewUrl?: string;
}

interface ChatComposerProps {
  activeSessionId: string | null;
  isStreaming: boolean;
  isSending: boolean;
  onSend: (content: string, attachmentIds: string[]) => Promise<void>;
  onStop: () => Promise<void>;
  externalDraft?: string;
  onClearExternalDraft?: () => void;
}

function useNarrow(breakpoint = 768) {
  const query = '(max-width: ' + String(breakpoint) + 'px)';
  const [narrow, setNarrow] = useState(
    () =>
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia(query).matches,
  );
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia(query);
    const listener = (e: MediaQueryListEvent) => setNarrow(e.matches);
    mq.addEventListener('change', listener);
    setNarrow(mq.matches);
    return () => mq.removeEventListener('change', listener);
  }, [query]);
  return narrow;
}

export function ChatComposer({
  activeSessionId,
  isStreaming,
  isSending,
  onSend,
  onStop,
  externalDraft,
  onClearExternalDraft,
}: ChatComposerProps) {
  const isNarrow = useNarrow();
  const [content, setContent] = useState('');
  const [attachments, setAttachments] = useState<PendingAttachment[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const acquiredPreviewIdsRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    const acquiredSet = acquiredPreviewIdsRef.current;
    return () => {
      for (const fileId of acquiredSet) {
        releaseAuthenticatedPreviewUrl(fileId);
      }
      acquiredSet.clear();
    };
  }, []);

  useEffect(() => {
    if (externalDraft) {
      setContent(externalDraft);
      onClearExternalDraft?.();
      textareaRef.current?.focus();
    }
  }, [externalDraft, onClearExternalDraft]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [content]);

  const uploadFiles = async (files: FileList | File[]) => {
    const list = Array.from(files);
    if (list.length === 0) return;
    setUploadError(null);

    for (const file of list) {
      const localId = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      setAttachments((prev) => [...prev, { localId, filename: file.name, uploading: true }]);

      try {
        const uploaded = await filesApi.upload(file, activeSessionId);
        let previewUrl: string | undefined;
        if (uploaded.has_preview || uploaded.kind === 'image') {
          try {
            previewUrl = await getAuthenticatedPreviewUrl(uploaded.id);
            acquiredPreviewIdsRef.current.add(uploaded.id);
          } catch {
            // Preview is optional
          }
        }
        setAttachments((prev) =>
          prev.map((item) =>
            item.localId === localId
              ? { ...item, uploading: false, attachment: uploaded, previewUrl }
              : item,
          ),
        );
      } catch (err) {
        const msg = err instanceof ApiError ? err.detail : '文件上传失败';
        setUploadError(`${file.name}: ${msg}`);
        setAttachments((prev) =>
          prev.map((item) =>
            item.localId === localId ? { ...item, uploading: false, error: msg } : item,
          ),
        );
      }
    }
  };

  const handleRemoveAttachment = (localId: string) => {
    setAttachments((prev) => {
      const target = prev.find((item) => item.localId === localId);
      const fileId = target?.attachment?.id;
      if (fileId && acquiredPreviewIdsRef.current.has(fileId)) {
        releaseAuthenticatedPreviewUrl(fileId);
        acquiredPreviewIdsRef.current.delete(fileId);
      }
      return prev.filter((item) => item.localId !== localId);
    });
  };

  const hasUploading = attachments.some((a) => a.uploading);
  const readyAttachmentIds = attachments
    .filter((a) => a.attachment && !a.uploading && !a.error)
    .map((a) => a.attachment!.id);

  const canSend =
    !isStreaming &&
    !isSending &&
    !hasUploading &&
    (content.trim().length > 0 || readyAttachmentIds.length > 0);

  const handleSend = async () => {
    if (!canSend) return;
    const textToSend = content;
    const idsToSend = [...readyAttachmentIds];
    for (const fileId of acquiredPreviewIdsRef.current) {
      releaseAuthenticatedPreviewUrl(fileId);
    }
    acquiredPreviewIdsRef.current.clear();
    setContent('');
    setAttachments([]);
    setUploadError(null);
    try {
      await onSend(textToSend, idsToSend);
    } catch {
      setContent(textToSend);
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (canSend) void handleSend();
    }
  };

  const handlePaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const files = e.clipboardData?.files;
    if (files && files.length > 0) {
      e.preventDefault();
      void uploadFiles(files);
    }
  };

  const handleDragOver = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    if (!isDragging) setIsDragging(true);
  };

  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer?.files && e.dataTransfer.files.length > 0) {
      void uploadFiles(e.dataTransfer.files);
    }
  };

  return (
    <div
      className="ds-composer-safe"
      style={{
        padding: '8px 16px 8px',
        background: cssVar.colorBgContainer,
      }}
    >
      <div
        className="ds-composer-shell"
        style={{
          maxWidth: 820,
          margin: '0 auto',
          borderRadius: 16,
          border: `1px solid ${isDragging ? cssVar.colorPrimary : cssVar.colorBorder}`,
          background: isDragging ? cssVar.colorPrimaryBg : cssVar.colorBgElevated,
          padding: '10px 12px',
        }}
        onDragLeave={handleDragLeave}
        onDragOver={handleDragOver}
        onDrop={handleDrop}
      >
        {attachments.length > 0 && (
          <Flexbox horizontal wrap="wrap" gap={8} style={{ marginBottom: 8 }}>
            {attachments.map((item) => (
              <Flexbox
                key={item.localId}
                horizontal
                align="center"
                gap={6}
                style={{
                  padding: '4px 8px',
                  borderRadius: 8,
                  background: cssVar.colorFillTertiary,
                  border: `1px solid ${item.error ? cssVar.colorErrorBorder : cssVar.colorBorderSecondary}`,
                  maxWidth: 260,
                }}
              >
                {item.uploading ? (
                  <Spin size="small" />
                ) : item.previewUrl ? (
                  <img
                    alt={item.filename}
                    src={item.previewUrl}
                    style={{
                      width: 24,
                      height: 24,
                      borderRadius: 4,
                      objectFit: 'cover',
                      flexShrink: 0,
                    }}
                  />
                ) : (
                  renderComposerFileIcon(item.attachment)
                )}

                <Text ellipsis style={{ fontSize: 12, flex: 1 }} title={item.filename}>
                  {item.filename}
                </Text>

                {item.error ? (
                  <Tag color="red" size="small">
                    上传失败
                  </Tag>
                ) : item.attachment?.parse_status === 'failed' ? (
                  <Tag color="red" size="small">
                    解析失败
                  </Tag>
                ) : item.attachment?.parse_status === 'ready' ? (
                  <Tag color="green" size="small">
                    就绪
                  </Tag>
                ) : null}

                <ActionIcon
                  icon={X}
                  size="small"
                  title="移除附件"
                  onClick={() => handleRemoveAttachment(item.localId)}
                />
              </Flexbox>
            ))}
          </Flexbox>
        )}

        {uploadError && (
          <Text style={{ fontSize: 12, color: cssVar.colorError, marginBottom: 6, display: 'block' }}>
            {uploadError}
          </Text>
        )}

        <textarea
          ref={textareaRef}
          placeholder={
            isNarrow
              ? '输入消息，可粘贴图片或文档'
              : '输入消息，Enter 发送，Shift + Enter 换行，支持拖拽或粘贴图片/文档...'
          }
          rows={1}
          style={{
            width: '100%',
            border: 'none',
            outline: 'none',
            resize: 'none',
            background: 'transparent',
            color: cssVar.colorText,
            fontSize: 14,
            lineHeight: 1.65,
            maxHeight: 200,
            overflowY: 'auto',
            fontFamily: 'inherit',
          }}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
        />

        <Flexbox horizontal align="center" justify="space-between" gap={8} style={{ marginTop: 8 }}>
          <Flexbox horizontal align="center" gap={6} style={{ minWidth: 0, flex: 1 }}>
            <input
              ref={fileInputRef}
              multiple
              style={{ display: 'none' }}
              type="file"
              onChange={(e) => {
                if (e.target.files) {
                  void uploadFiles(e.target.files);
                  e.target.value = '';
                }
              }}
            />
            <ActionIcon
              icon={Paperclip}
              size="small"
              title="上传图片或文档（最大 25MB）"
              onClick={() => fileInputRef.current?.click()}
            />
            <Text
              ellipsis
              style={{ fontSize: 11, color: cssVar.colorTextQuaternary, minWidth: 0 }}
            >
              支持图片、PDF、Word、Excel、CSV 与代码文件
            </Text>
          </Flexbox>

          {isStreaming ? (
            <Button
              danger
              className="ds-send-btn-motion"
              icon={<Square size={13} />}
              size="small"
              style={{ flexShrink: 0 }}
              variant="outline"
              onClick={() => void onStop()}
            >
              停止
            </Button>
          ) : (
            <Button
              className="ds-send-btn-motion"
              disabled={!canSend}
              icon={<Send size={14} />}
              loading={isSending}
              size="small"
              style={{ flexShrink: 0 }}
              variant="primary"
              onClick={() => void handleSend()}
            >
              发送
            </Button>
          )}
        </Flexbox>
      </div>
      <SafeArea position="bottom" />
    </div>
  );
}
