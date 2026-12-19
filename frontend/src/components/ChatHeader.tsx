import { ActionIcon, Flexbox, Select, Switch, Text, cssVar } from '@lobehub/ui';
import { Brain, Menu, PanelLeftOpen } from 'lucide-react';
import type { ReactNode } from 'react';
import { useChatStore } from '../store/chatStore';
import type { AllowedModel, AllowedReasoningEffort } from '../types/api';
import { ExportMenu } from './ExportMenu';

interface ChatHeaderProps {
  sidebarCollapsed: boolean;
  onExpandSidebar: () => void;
  onOpenMobileNav?: () => void;
  isMobile?: boolean;
  exportSlot?: ReactNode;
}

const MODEL_OPTIONS = [
  { label: 'Flash', value: 'deepseek-flash' },
  { label: 'V4 Pro', value: 'deepseek-v4-pro' },
];

const EFFORT_OPTIONS = [
  { label: '低', value: 'low' },
  { label: '高', value: 'high' },
  { label: '最大', value: 'max' },
];

export function ChatHeader({
  sidebarCollapsed,
  onExpandSidebar,
  onOpenMobileNav,
  isMobile = false,
  exportSlot,
}: ChatHeaderProps) {
  const {
    sessions,
    activeSessionId,
    model,
    thinkingEnabled,
    reasoningEffort,
    setModel,
    setThinkingEnabled,
    setReasoningEffort,
  } = useChatStore();

  const activeSession = sessions.find((s) => s.id === activeSessionId);
  const title = activeSession?.title || '新对话';

  const modelSelect = (
    <Select
      aria-label="选择模型"
      options={MODEL_OPTIONS}
      size="small"
      style={{ width: isMobile ? 104 : 132 }}
      value={model}
      onChange={(val) => {
        if (val === 'deepseek-flash' || val === 'deepseek-v4-pro') {
          void setModel(val as AllowedModel);
        }
      }}
    />
  );

  const thinkingToggle = (
    <Flexbox
      horizontal
      align="center"
      gap={6}
      style={{
        padding: isMobile ? '4px 8px' : '4px 10px',
        borderRadius: 8,
        background: thinkingEnabled ? cssVar.colorPrimaryBg : cssVar.colorFillTertiary,
        border: `1px solid ${thinkingEnabled ? cssVar.colorPrimaryBorder : 'transparent'}`,
        minHeight: 36,
      }}
    >
      <Brain
        size={14}
        style={{
          color: thinkingEnabled ? cssVar.colorPrimary : cssVar.colorTextSecondary,
          flexShrink: 0,
        }}
      />
      <Text
        style={{
          fontSize: 12,
          color: thinkingEnabled ? cssVar.colorPrimary : cssVar.colorTextSecondary,
          whiteSpace: 'nowrap',
        }}
      >
        深度思考
      </Text>
      <Switch
        aria-label="深度思考"
        checked={thinkingEnabled}
        size="small"
        onChange={(checked) => void setThinkingEnabled(checked)}
      />
    </Flexbox>
  );

  const effortSelect = thinkingEnabled ? (
    <Select
      aria-label="思考强度"
      options={EFFORT_OPTIONS}
      size="small"
      style={{ width: isMobile ? 76 : 88 }}
      value={reasoningEffort}
      onChange={(val) => {
        if (val === 'low' || val === 'high' || val === 'max') {
          void setReasoningEffort(val as AllowedReasoningEffort);
        }
      }}
    />
  ) : null;

  const titleBlock = (
    <Flexbox
      horizontal
      align="center"
      gap={6}
      style={{
        minWidth: 0,
        flex: isMobile ? undefined : 1,
        width: isMobile ? '100%' : undefined,
        minHeight: isMobile ? 44 : undefined,
      }}
    >
      {isMobile ? (
        <ActionIcon
          aria-label="打开会话列表"
          icon={Menu}
          size="middle"
          title="打开会话列表"
          onClick={() => onOpenMobileNav?.() ?? onExpandSidebar()}
        />
      ) : (
        sidebarCollapsed && (
          <ActionIcon
            icon={PanelLeftOpen}
            size="small"
            title="展开侧边栏"
            onClick={onExpandSidebar}
          />
        )
      )}
      <Text
        ellipsis
        style={{
          fontSize: isMobile ? 15 : 15,
          fontWeight: 600,
          color: cssVar.colorText,
          minWidth: 0,
        }}
        title={title}
      >
        {title}
      </Text>
    </Flexbox>
  );

  return (
    <Flexbox
      horizontal={!isMobile}
      align={isMobile ? 'stretch' : 'center'}
      justify="space-between"
      style={{
        height: isMobile ? 'auto' : 'var(--ds-header-height)',
        minHeight: 'var(--ds-header-height)',
        padding: isMobile ? '0 10px' : '0 16px',
        paddingTop: 'env(safe-area-inset-top, 0px)',
        borderBottom: `1px solid ${cssVar.colorBorderSecondary}`,
        background: cssVar.colorBgContainer,
        gap: isMobile ? 0 : 8,
        zIndex: 5,
      }}
    >
      {titleBlock}

      {isMobile ? (
        <Flexbox
          horizontal
          align="center"
          gap={8}
          wrap="wrap"
          className="ds-header-mobile-controls"
          style={{ width: '100%', paddingBottom: 8, paddingLeft: 2 }}
        >
          {modelSelect}
          {thinkingToggle}
          {effortSelect}
        </Flexbox>
      ) : (
        <Flexbox horizontal align="center" gap={10} style={{ flexShrink: 0 }}>
          {modelSelect}
          {thinkingToggle}
          {effortSelect}
          {exportSlot ??
            (activeSessionId ? <ExportMenu id={activeSessionId} scope="session" /> : null)}
        </Flexbox>
      )}
    </Flexbox>
  );
}
