import { Button, Center, Flexbox, Spin, Text, cssVar } from '@lobehub/ui';
import { ArrowDown } from 'lucide-react';
import type { ReactNode } from 'react';
import { useStickToBottom } from '../hooks/useStickToBottom';
import type { ArtifactStatesByMessage } from '../store/chatStore';
import type { MessageResponse } from '../types/api';
import type { ArtifactSegment } from '../utils/artifactParser';
import { EmptyOrbitMark } from './BrandMark';
import { MessageItem } from './MessageItem';

interface MessageListProps {
  messages: MessageResponse[];
  sessionId?: string | null;
  isLoading: boolean;
  isBusy: boolean;
  appearance?: 'light' | 'dark';
  artifactStatesByMessage?: ArtifactStatesByMessage;
  onSaveArtifactState?: (
    messageId: string,
    artifactIndex: number,
    state: Record<string, unknown>,
  ) => Promise<void> | void;
  onSendPrompt?: (text: string) => Promise<void> | void;
  onRegenerate: (messageId: string) => void;
  onEditAndResend: (messageId: string, content: string) => Promise<void>;
  onSelectPrompt?: (prompt: string) => void;
  renderMessageExportSlot?: (message: MessageResponse) => ReactNode;
  renderArtifact?: (artifact: ArtifactSegment, message: MessageResponse) => ReactNode;
}

const STARTER_PROMPTS = [
  '帮我总结一份项目周报模板',
  '用 Python 写一个异步爬虫示例',
  '对比分析 PostgreSQL 和 MySQL 的适用场景',
];

export function MessageList({
  messages,
  sessionId = null,
  isLoading,
  isBusy,
  appearance = 'light',
  artifactStatesByMessage,
  onSaveArtifactState,
  onSendPrompt,
  onRegenerate,
  onEditAndResend,
  onSelectPrompt,
  renderMessageExportSlot,
  renderArtifact,
}: MessageListProps) {
  const lastMsg = messages[messages.length - 1];
  const scrollDep = `${messages.length}:${lastMsg?.id ?? ''}:${lastMsg?.content.length ?? 0}:${lastMsg?.reasoning_content.length ?? 0}`;

  const { containerRef, isPinned, scrollToBottom } = useStickToBottom<HTMLDivElement>({
    threshold: 48,
    dependency: scrollDep,
  });

  return (
    <div
      style={{
        position: 'relative',
        flex: 1,
        minHeight: 0,
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      <div
        ref={containerRef}
        className="ds-scroll-thin"
        style={{
          flex: 1,
          overflowY: 'auto',
          padding: '16px 12px 72px',
        }}
      >
        {isLoading ? (
          <Center style={{ height: '100%' }}>
            <Spin />
          </Center>
        ) : messages.length === 0 ? (
          <Center style={{ height: '100%', padding: '0 12px' }}>
            <Flexbox align="center" gap={16} style={{ maxWidth: 520, textAlign: 'center' }}>
              <div style={{ color: cssVar.colorPrimary }}>
                <EmptyOrbitMark size={72} />
              </div>
              <Text style={{ fontSize: 20, fontWeight: 600 }}>有什么我可以帮你的？</Text>
              <Text style={{ fontSize: 13, color: cssVar.colorTextSecondary }}>
                支持多轮对话、深度思考、图片与文档解析，以及实时断点续传流式输出。
              </Text>
              {onSelectPrompt && (
                <Flexbox horizontal wrap="wrap" gap={8} justify="center" style={{ marginTop: 4 }}>
                  {STARTER_PROMPTS.map((prompt) => (
                    <Button
                      key={prompt}
                      size="small"
                      variant="outline"
                      onClick={() => onSelectPrompt(prompt)}
                    >
                      {prompt}
                    </Button>
                  ))}
                </Flexbox>
              )}
            </Flexbox>
          </Center>
        ) : (
          <Flexbox className="ds-message-column" gap={4} style={{ paddingInline: 0 }}>
            {messages.map((msg) => (
              <MessageItem
                key={msg.id}
                appearance={appearance}
                artifactStates={artifactStatesByMessage?.[msg.id]}
                isBusy={isBusy}
                message={msg}
                sessionId={sessionId}
                renderArtifact={renderArtifact}
                renderExportSlot={renderMessageExportSlot}
                onEditAndResend={onEditAndResend}
                onRegenerate={onRegenerate}
                onSaveArtifactState={onSaveArtifactState}
                onSendPrompt={onSendPrompt}
              />
            ))}
          </Flexbox>
        )}
      </div>

      {!isPinned && messages.length > 0 && (
        <div
          className="ds-back-bottom"
          style={{
            position: 'absolute',
            right: 16,
            bottom: 16,
            zIndex: 10,
            pointerEvents: 'none',
          }}
        >
          <Button
            aria-label="回到底部"
            icon={<ArrowDown size={14} />}
            shape="round"
            size="small"
            style={{
              boxShadow: cssVar.boxShadowSecondary,
              background: cssVar.colorBgElevated,
              pointerEvents: 'auto',
            }}
            title="回到底部"
            variant="outline"
            onClick={() => scrollToBottom('smooth')}
          />
        </div>
      )}
    </div>
  );
}
