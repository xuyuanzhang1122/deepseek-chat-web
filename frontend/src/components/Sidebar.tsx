import { ActionIcon, Avatar, Button, Flexbox, Input, Text, cssVar } from '@lobehub/ui';
import {
  Check,
  MessageSquare,
  Moon,
  PanelLeftClose,
  Pencil,
  Plus,
  Search,
  Settings,
  Sun,
  Trash2,
  X,
} from 'lucide-react';
import { useState, type CSSProperties } from 'react';
import { useAuthStore } from '../store/authStore';
import { useChatStore } from '../store/chatStore';

interface SidebarProps {
  collapsed: boolean;
  onToggleCollapse: () => void;
  onOpenSettings: () => void;
  resolvedAppearance: 'light' | 'dark';
  /** Called after a navigation action (select/create session) — used to close mobile drawer. */
  onNavigate?: () => void;
  /** Hide the collapse control (mobile drawer). */
  hideCollapse?: boolean;
  className?: string;
  style?: CSSProperties;
}

export function Sidebar({
  collapsed,
  onToggleCollapse,
  onOpenSettings,
  resolvedAppearance,
  onNavigate,
  hideCollapse = false,
  className,
  style,
}: SidebarProps) {
  const { user, setThemeLocal, updateSettings } = useAuthStore();
  const {
    sessions,
    searchQuery,
    activeSessionId,
    setSearchQuery,
    selectSession,
    startNewChatDraft,
    renameSession,
    deleteSession,
  } = useChatStore();

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  if (collapsed) {
    return null;
  }

  const handleStartRename = (sessionId: string, currentTitle: string) => {
    setConfirmDeleteId(null);
    setEditingId(sessionId);
    setEditingTitle(currentTitle);
  };

  const handleConfirmRename = async (sessionId: string) => {
    const trimmed = editingTitle.trim();
    if (trimmed) {
      await renameSession(sessionId, trimmed);
    }
    setEditingId(null);
    setEditingTitle('');
  };

  const handleCancelRename = () => {
    setEditingId(null);
    setEditingTitle('');
  };

  const handleConfirmDelete = async (sessionId: string) => {
    await deleteSession(sessionId);
    setConfirmDeleteId(null);
  };

  const handleToggleTheme = () => {
    const nextTheme = resolvedAppearance === 'dark' ? 'light' : 'dark';
    setThemeLocal(nextTheme);
    void updateSettings({ theme: nextTheme }).catch(() => {
      // Local theme already updated
    });
  };

  return (
    <Flexbox
      as="aside"
      className={className}
      style={{
        width: '100%',
        minWidth: 0,
        height: '100%',
        background: cssVar.colorBgLayout,
        borderRight: `1px solid ${cssVar.colorBorderSecondary}`,
        display: 'flex',
        flexDirection: 'column',
        ...style,
      }}
    >
      {/* Top Header */}
      <Flexbox
        horizontal
        align="center"
        justify="space-between"
        style={{
          height: 56,
          padding: '0 12px 0 16px',
          borderBottom: `1px solid ${cssVar.colorBorderSecondary}`,
        }}
      >
        <Text style={{ fontWeight: 600, fontSize: 15, letterSpacing: '-0.01em' }}>
          DeepSeek Chat
        </Text>
        {!hideCollapse && (
          <ActionIcon
            icon={PanelLeftClose}
            size="small"
            title="收起侧边栏"
            onClick={onToggleCollapse}
          />
        )}
      </Flexbox>

      {/* New Chat & Search */}
      <Flexbox gap={10} style={{ padding: '12px 12px 8px' }}>
        <Button
          block
          icon={<Plus size={16} />}
          variant="primary"
          onClick={() => {
            startNewChatDraft();
            onNavigate?.();
          }}
        >
          新建对话
        </Button>

        <Input
          allowClear
          placeholder="搜索历史对话..."
          prefix={<Search size={14} style={{ color: cssVar.colorTextTertiary }} />}
          size="small"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
        />
      </Flexbox>

      {/* Session List */}
      <Flexbox
        className="ds-scroll-thin"
        flex={1}
        gap={2}
        style={{
          overflowY: 'auto',
          padding: '4px 8px 12px',
        }}
      >
        {sessions.length === 0 ? (
          <Flexbox
            align="center"
            justify="center"
            style={{
              padding: '32px 12px',
              color: cssVar.colorTextTertiary,
              fontSize: 13,
              textAlign: 'center',
            }}
          >
            {searchQuery.trim() ? '未找到匹配的对话' : '暂无历史对话'}
          </Flexbox>
        ) : (
          sessions.map((session) => {
            const isActive = session.id === activeSessionId;
            const isEditing = editingId === session.id;
            const isConfirmingDelete = confirmDeleteId === session.id;

            return (
              <Flexbox
                key={session.id}
                horizontal
                align="center"
                gap={6}
                style={{
                  padding: '8px 10px',
                  borderRadius: 8,
                  cursor: isEditing ? 'default' : 'pointer',
                  background: isActive ? cssVar.colorFillSecondary : 'transparent',
                  color: isActive ? cssVar.colorText : cssVar.colorTextSecondary,
                  transition: 'background 0.15s ease',
                  minHeight: 38,
                }}
                onClick={() => {
                  if (!isEditing && !isConfirmingDelete) {
                    void selectSession(session.id);
                    onNavigate?.();
                  }
                }}
              >
                <MessageSquare
                  size={14}
                  style={{
                    flexShrink: 0,
                    color: isActive ? cssVar.colorPrimary : cssVar.colorTextTertiary,
                  }}
                />

                {isEditing ? (
                  <Flexbox horizontal align="center" flex={1} gap={4}>
                    <Input
                      autoFocus
                      size="small"
                      style={{ flex: 1 }}
                      value={editingTitle}
                      onChange={(e) => setEditingTitle(e.target.value)}
                      onClick={(e) => e.stopPropagation()}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          void handleConfirmRename(session.id);
                        } else if (e.key === 'Escape') {
                          handleCancelRename();
                        }
                      }}
                    />
                    <ActionIcon
                      icon={Check}
                      size="small"
                      title="保存"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleConfirmRename(session.id);
                      }}
                    />
                    <ActionIcon
                      icon={X}
                      size="small"
                      title="取消"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleCancelRename();
                      }}
                    />
                  </Flexbox>
                ) : isConfirmingDelete ? (
                  <Flexbox horizontal align="center" flex={1} gap={4} justify="space-between">
                    <Text style={{ fontSize: 12, color: cssVar.colorError }}>确认删除？</Text>
                    <Flexbox horizontal gap={2}>
                      <ActionIcon
                        danger
                        icon={Check}
                        size="small"
                        title="确认删除"
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleConfirmDelete(session.id);
                        }}
                      />
                      <ActionIcon
                        icon={X}
                        size="small"
                        title="取消"
                        onClick={(e) => {
                          e.stopPropagation();
                          setConfirmDeleteId(null);
                        }}
                      />
                    </Flexbox>
                  </Flexbox>
                ) : (
                  <>
                    <Text
                      ellipsis
                      style={{
                        flex: 1,
                        fontSize: 13,
                        fontWeight: isActive ? 500 : 400,
                        color: isActive ? cssVar.colorText : cssVar.colorTextSecondary,
                      }}
                      title={session.title}
                    >
                      {session.title}
                    </Text>

                    <Flexbox
                      horizontal
                      gap={2}
                      style={{ flexShrink: 0, opacity: isActive ? 1 : 0.65 }}
                    >
                      <ActionIcon
                        icon={Pencil}
                        size="small"
                        title="重命名"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleStartRename(session.id, session.title);
                        }}
                      />
                      <ActionIcon
                        danger
                        icon={Trash2}
                        size="small"
                        title="删除"
                        onClick={(e) => {
                          e.stopPropagation();
                          setEditingId(null);
                          setConfirmDeleteId(session.id);
                        }}
                      />
                    </Flexbox>
                  </>
                )}
              </Flexbox>
            );
          })
        )}
      </Flexbox>

      {/* Footer: Theme toggle & User settings */}
      <Flexbox
        horizontal
        align="center"
        justify="space-between"
        style={{
          padding: '10px 12px',
          borderTop: `1px solid ${cssVar.colorBorderSecondary}`,
        }}
      >
        <Flexbox
          horizontal
          align="center"
          gap={8}
          style={{ cursor: 'pointer', minWidth: 0, flex: 1 }}
          onClick={onOpenSettings}
        >
          <Avatar
            avatar={user?.username?.slice(0, 1).toUpperCase() || 'U'}
            size={28}
            style={{ flexShrink: 0 }}
          />
          <Flexbox style={{ minWidth: 0 }}>
            <Text ellipsis style={{ fontSize: 13, fontWeight: 500 }}>
              {user?.username || '用户'}
            </Text>
          </Flexbox>
        </Flexbox>

        <Flexbox horizontal align="center" gap={2}>
          <ActionIcon
            icon={resolvedAppearance === 'dark' ? Sun : Moon}
            size="small"
            title={resolvedAppearance === 'dark' ? '切换浅色主题' : '切换深色主题'}
            onClick={handleToggleTheme}
          />
          <ActionIcon
            aria-label="账号与偏好设置"
            icon={Settings}
            size="small"
            title="账号与偏好设置"
            onClick={onOpenSettings}
          />
        </Flexbox>
      </Flexbox>
    </Flexbox>
  );
}
