import {
  ActionIcon,
  Alert,
  Button,
  Flexbox,
  Markdown,
  Tag,
  Text,
  TextArea,
  cssVar,
} from '@lobehub/ui';
import { ChatItem, LoadingDots } from '@lobehub/ui/chat';
import {
  Brain,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  Pencil,
  RefreshCw,
  Sparkles,
  UserRound,
} from 'lucide-react';
import { type ReactNode, useEffect, useMemo, useState } from 'react';
import {
  filesApi,
  getAuthenticatedPreviewUrl,
  releaseAuthenticatedPreviewUrl,
} from '../api/client';
import type { MessageAttachmentRef, MessageResponse } from '../types/api';
import { type ArtifactSegment, parseArtifactSegments } from '../utils/artifactParser';
import { ArtifactRenderer } from './ArtifactRenderer';
import { ExportMenu } from './ExportMenu';
import { ToolCallPanel } from './ToolCallPanel';

function renderAttachmentIcon(kind: string, mimeType: string) {
  const iconStyle = { color: cssVar.colorTextSecondary, flexShrink: 0 };
  if (kind === 'image' || mimeType.startsWith('image/')) {
    return <ImageIcon size={16} style={iconStyle} />;
  }
  if (kind === 'code') {
    return <FileCode2 size={16} style={iconStyle} />;
  }
  if (
    mimeType.includes('spreadsheet') ||
    mimeType.includes('excel') ||
    mimeType === 'text/csv'
  ) {
    return <FileSpreadsheet size={16} style={iconStyle} />;
  }
  return <FileText size={16} style={iconStyle} />;
}

function AttachmentBadge({ attachment }: { attachment: MessageAttachmentRef }) {
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const canHavePreview =
    attachment.kind === 'image' ||
    attachment.mime_type.startsWith('image/') ||
    attachment.mime_type === 'application/pdf';

  useEffect(() => {
    if (!canHavePreview) return;
    let active = true;
    let acquired = false;

    getAuthenticatedPreviewUrl(attachment.id)
      .then((url) => {
        acquired = true;
        if (active) {
          setPreviewUrl(url);
        } else {
          releaseAuthenticatedPreviewUrl(attachment.id);
        }
      })
      .catch(() => {
        // Preview is optional (e.g. text-only PDFs have no rendered PNG preview)
      });

    return () => {
      active = false;
      if (acquired) {
        releaseAuthenticatedPreviewUrl(attachment.id);
      }
    };
  }, [attachment.id, canHavePreview]);

  const statusLabel =
    attachment.parse_status === 'ready'
      ? '就绪'
      : attachment.parse_status === 'failed'
        ? '解析失败'
        : attachment.parse_status === 'pending'
          ? '解析中'
          : attachment.parse_status;

  return (
    <Flexbox
      horizontal
      align="center"
      gap={8}
      style={{
        padding: '6px 10px',
        borderRadius: 10,
        background: cssVar.colorBgContainer,
        border: `1px solid ${cssVar.colorBorderSecondary}`,
        maxWidth: 280,
        cursor: 'pointer',
      }}
      title="点击下载附件"
      onClick={() => void filesApi.download(attachment.id, attachment.filename)}
    >
      {previewUrl ? (
        <img
          alt={attachment.filename}
          src={previewUrl}
          style={{
            width: 32,
            height: 32,
            borderRadius: 6,
            objectFit: 'cover',
            flexShrink: 0,
          }}
        />
      ) : (
        renderAttachmentIcon(attachment.kind, attachment.mime_type)
      )}
      <Flexbox style={{ minWidth: 0, flex: 1 }}>
        <Text ellipsis style={{ fontSize: 12, fontWeight: 500 }}>
          {attachment.filename}
        </Text>
        <Text style={{ fontSize: 11, color: cssVar.colorTextTertiary }}>{statusLabel}</Text>
      </Flexbox>
    </Flexbox>
  );
}

export interface MessageItemProps {
  message: MessageResponse;
  sessionId?: string | null;
  isBusy?: boolean;
  appearance?: 'light' | 'dark';
  artifactStates?: Record<number, Record<string, unknown>>;
  onSaveArtifactState?: (
    messageId: string,
    artifactIndex: number,
    state: Record<string, unknown>,
  ) => Promise<void> | void;
  onSendPrompt?: (text: string) => Promise<void> | void;
  onRegenerate?: (messageId: string) => void;
  onEditAndResend?: (messageId: string, content: string) => Promise<void> | void;
  renderExportSlot?: (message: MessageResponse) => ReactNode;
  renderArtifact?: (artifact: ArtifactSegment, message: MessageResponse) => ReactNode;
}

export function MessageItem({
  message,
  sessionId = null,
  isBusy = false,
  appearance = 'light',
  artifactStates,
  onSaveArtifactState,
  onSendPrompt,
  onRegenerate,
  onEditAndResend,
  renderExportSlot,
  renderArtifact,
}: MessageItemProps) {
  const isUser = message.role === 'user';
  const isStreaming = message.status === 'streaming';
  const isThinkingActive = isStreaming && Boolean(message.reasoning_content) && !message.content;

  const [reasoningOpen, setReasoningOpen] = useState(isThinkingActive);
  const [copied, setCopied] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [editDraft, setEditDraft] = useState(message.content);

  useEffect(() => {
    if (isThinkingActive) {
      setReasoningOpen(true);
    }
  }, [isThinkingActive]);

  const segments = useMemo(
    () => (isUser ? [] : parseArtifactSegments(message.content)),
    [isUser, message.content],
  );

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content || '');
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // Ignore clipboard failures in restricted contexts
    }
  };

  const handleSaveEdit = async () => {
    const trimmed = editDraft.trim();
    if (!trimmed || !onEditAndResend) return;
    setIsEditing(false);
    await onEditAndResend(message.id, trimmed);
  };

  const attachmentRow =
    message.attachments_json && message.attachments_json.length > 0 ? (
      <Flexbox horizontal wrap="wrap" gap={8} justify={isUser ? 'flex-end' : 'flex-start'}>
        {message.attachments_json.map((att) => (
          <AttachmentBadge key={att.id} attachment={att} />
        ))}
      </Flexbox>
    ) : null;

  if (isUser) {
    const userActions = !isEditing ? (
      <Flexbox className="ds-action-bar" horizontal align="center" gap={2} style={{ opacity: 0.85 }}>
        <ActionIcon
          icon={copied ? Check : Copy}
          size="small"
          title={copied ? '已复制' : '复制'}
          onClick={() => void handleCopy()}
        />
        {onEditAndResend && (
          <ActionIcon
            disabled={isBusy}
            icon={Pencil}
            size="small"
            title="编辑并重发"
            onClick={() => {
              setEditDraft(message.content);
              setIsEditing(true);
            }}
          />
        )}
      </Flexbox>
    ) : null;

    const userMessage = isEditing ? (
      <Flexbox
        gap={8}
        style={{
          width: 'min(100%, 640px)',
          padding: 12,
          borderRadius: 12,
          background: cssVar.colorBgContainer,
          border: `1px solid ${cssVar.colorPrimaryBorder}`,
        }}
      >
        <TextArea
          autoFocus
          autoSize={{ minRows: 2, maxRows: 8 }}
          value={editDraft}
          onChange={(e) => setEditDraft(e.target.value)}
        />
        <Flexbox horizontal gap={8} justify="flex-end">
          <Button
            size="small"
            variant="outline"
            onClick={() => {
              setIsEditing(false);
              setEditDraft(message.content);
            }}
          >
            取消
          </Button>
          <Button
            disabled={!editDraft.trim() || isBusy}
            size="small"
            variant="primary"
            onClick={() => void handleSaveEdit()}
          >
            保存并重发
          </Button>
        </Flexbox>
      </Flexbox>
    ) : (
      <div
        className="ds-msg-body"
        style={{
          whiteSpace: 'pre-wrap',
          wordBreak: 'break-word',
          lineHeight: 1.65,
          fontSize: 14,
        }}
      >
        {message.content}
      </div>
    );

    return (
      <ChatItem
        avatar={{
          avatar: <UserRound size={16} />,
          backgroundColor: cssVar.colorFillSecondary,
          title: '你',
        }}
        className="ds-chat-item"
        message=""
        placement="right"
        primary
        renderMessage={() => (
          <Flexbox gap={8} style={{ minWidth: 0, width: '100%' }}>
            {attachmentRow}
            {userMessage}
            {userActions}
          </Flexbox>
        )}
        showTitle={false}
        variant="bubble"
      />
    );
  }

  const reasoningPanel = message.reasoning_content ? (
    <Flexbox
      style={{
        borderRadius: 10,
        border: `1px solid ${cssVar.colorBorderSecondary}`,
        background: cssVar.colorFillQuaternary,
        overflow: 'hidden',
        marginBottom: 4,
      }}
    >
      <button
        aria-expanded={reasoningOpen}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 6,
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
        onClick={() => setReasoningOpen((v) => !v)}
      >
        {reasoningOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        <Brain size={14} />
        <span>思考过程</span>
        {isThinkingActive && (
          <span className="ds-streaming-dot" style={{ marginLeft: 4, color: cssVar.colorPrimary }} />
        )}
      </button>

      {reasoningOpen && (
        <div
          style={{
            padding: '8px 12px 10px 28px',
            fontSize: 13,
            lineHeight: 1.65,
            color: cssVar.colorTextSecondary,
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-word',
            borderTop: `1px solid ${cssVar.colorBorderSecondary}`,
          }}
        >
          {message.reasoning_content}
        </div>
      )}
    </Flexbox>
  ) : null;

  const assistantBody = message.content ? (
    <Flexbox className="ds-msg-body" gap={10}>
      {segments.map((seg, idx) => {
        if (seg.type === 'artifact') {
          if (renderArtifact) {
            return (
              <div key={`artifact-${seg.index}`}>
                {renderArtifact(seg, message)}
              </div>
            );
          }
          return (
            <ArtifactRenderer
              key={`artifact-${seg.index}`}
              appearance={appearance}
              artifact={seg}
              initialState={artifactStates?.[seg.index]}
              messageId={message.id}
              onSaveState={
                onSaveArtifactState
                  ? (artifactIndex, state) =>
                      onSaveArtifactState(message.id, artifactIndex, state)
                  : undefined
              }
              onSendPrompt={onSendPrompt}
            />
          );
        }
        return (
          <Markdown key={`md-${idx}`} fullFeaturedCodeBlock variant="chat">
            {seg.content}
          </Markdown>
        );
      })}
    </Flexbox>
  ) : isStreaming && !message.reasoning_content ? (
    <Flexbox horizontal align="center" gap={10} style={{ color: cssVar.colorTextTertiary }}>
      <LoadingDots size={7} variant="typing" />
      <Text style={{ fontSize: 13, color: cssVar.colorTextTertiary }}>正在思考...</Text>
    </Flexbox>
  ) : null;

  const titleAddon = (
    <Flexbox horizontal align="center" gap={8}>
      {isStreaming && (
        <Tag color="blue" size="small">
          <Flexbox horizontal align="center" gap={5}>
            <LoadingDots color={cssVar.colorPrimary} size={5} variant="dots" />
            <span>生成中</span>
          </Flexbox>
        </Tag>
      )}
      {message.status === 'canceled' && (
        <Tag color="orange" size="small">
          已停止
        </Tag>
      )}
      {message.status === 'error' && (
        <Tag color="red" size="small">
          生成出错
        </Tag>
      )}
    </Flexbox>
  );

  const assistantActions = !isStreaming ? (
    <Flexbox className="ds-action-bar" horizontal align="center" gap={4}>
      <ActionIcon
        icon={copied ? Check : Copy}
        size="small"
        title={copied ? '已复制' : '复制内容'}
        onClick={() => void handleCopy()}
      />
      {onRegenerate && (
        <ActionIcon
          disabled={isBusy}
          icon={RefreshCw}
          size="small"
          title="重新生成"
          onClick={() => onRegenerate(message.id)}
        />
      )}
      {renderExportSlot ? (
        renderExportSlot(message)
      ) : (
        <ExportMenu disabled={isBusy} id={message.id} scope="message" />
      )}
    </Flexbox>
  ) : null;

  return (
    <ChatItem
      aboveMessage={reasoningPanel}
      avatar={{
        avatar: <Sparkles size={16} />,
        backgroundColor: cssVar.colorPrimaryBg,
        title: message.model || 'DeepSeek',
      }}
      className="ds-chat-item"
      loading={isStreaming && !message.content && !message.reasoning_content}
      message=""
      placement="left"
      renderMessage={() => (
        <Flexbox gap={10} style={{ minWidth: 0, width: '100%' }}>
          {((message.tool_calls && message.tool_calls.length > 0) ||
            (message.tool_results && message.tool_results.length > 0)) && (
            <ToolCallPanel
              toolCalls={message.tool_calls}
              toolResults={message.tool_results}
              sessionId={sessionId}
            />
          )}
          {attachmentRow}
          {assistantBody}
          {message.status === 'error' && message.error_message && (
            <Alert title={message.error_message} type="error" />
          )}
          {assistantActions}
        </Flexbox>
      )}
      showTitle
      titleAddon={titleAddon}
      variant="docs"
    />
  );
}
