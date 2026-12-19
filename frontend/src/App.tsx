import {
  Alert,
  Center,
  ConfigProvider,
  Drawer,
  ModalHost,
  Spin,
  ThemeScope,
  ToastHost,
  TooltipGroup,
  cssVar,
  setLobeTheme,
} from '@lobehub/ui';
import { motion } from 'motion/react';
import { useEffect, useState } from 'react';
import { AuthPage } from './components/AuthPage';
import { ChatComposer } from './components/ChatComposer';
import { ChatHeader } from './components/ChatHeader';
import { MessageList } from './components/MessageList';
import { SettingsModal } from './components/SettingsModal';
import { Sidebar } from './components/Sidebar';
import { useAuthStore } from './store/authStore';
import { useChatStore } from './store/chatStore';
import type { AllowedTheme } from './types/api';

function resolveSystemAppearance(): 'light' | 'dark' {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return 'light';
  }
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function useResolvedAppearance(theme: AllowedTheme): 'light' | 'dark' {
  const [systemAppearance, setSystemAppearance] = useState<'light' | 'dark'>(
    resolveSystemAppearance,
  );

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const listener = (e: MediaQueryListEvent) => {
      setSystemAppearance(e.matches ? 'dark' : 'light');
    };
    mq.addEventListener('change', listener);
    return () => mq.removeEventListener('change', listener);
  }, []);

  return theme === 'auto' ? systemAppearance : theme;
}

function useIsMobile(breakpoint = 768) {
  const [isMobile, setIsMobile] = useState(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
    return window.matchMedia(`(max-width: ${breakpoint}px)`).matches;
  });

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia(`(max-width: ${breakpoint}px)`);
    const listener = (e: MediaQueryListEvent) => setIsMobile(e.matches);
    mq.addEventListener('change', listener);
    setIsMobile(mq.matches);
    return () => mq.removeEventListener('change', listener);
  }, [breakpoint]);

  return isMobile;
}

export function App() {
  const { user, theme, isInitialized, fetchMe } = useAuthStore();
  const {
    activeSessionId,
    messagesBySession,
    artifactStatesByMessage,
    isLoadingMessages,
    isSending,
    error: chatError,
    clearError: clearChatError,
    fetchSessions,
    syncDefaultsFromUser,
    sendMessage,
    stopGeneration,
    regenerateMessage,
    editAndResend,
    saveArtifactState,
    disconnectAllStreams,
  } = useChatStore();

  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [composerDraft, setComposerDraft] = useState<string | undefined>(undefined);

  const resolvedAppearance = useResolvedAppearance(theme);
  const isMobile = useIsMobile(768);

  useEffect(() => {
    setLobeTheme({ appearance: resolvedAppearance });
  }, [resolvedAppearance]);

  useEffect(() => {
    void fetchMe();
  }, [fetchMe]);

  useEffect(() => {
    if (!user) return;
    syncDefaultsFromUser({
      model: user.settings_json?.default_model,
      thinking: user.settings_json?.default_thinking,
      reasoningEffort: user.settings_json?.default_reasoning_effort,
    });
    void fetchSessions();
  }, [user, fetchSessions, syncDefaultsFromUser]);

  useEffect(() => {
    return () => {
      disconnectAllStreams();
    };
  }, [disconnectAllStreams]);

  useEffect(() => {
    if (!isMobile) setMobileNavOpen(false);
  }, [isMobile]);

  const activeMessages = activeSessionId ? (messagesBySession[activeSessionId] ?? []) : [];
  const isStreaming = activeMessages.some(
    (m) => m.role === 'assistant' && m.status === 'streaming',
  );

  const openSettings = () => {
    setMobileNavOpen(false);
    setSettingsOpen(true);
  };

  return (
    <ConfigProvider motion={motion}>
      <ThemeScope appearance={resolvedAppearance} style={{ height: '100%', width: '100%' }}>
        <TooltipGroup>
          <ToastHost />
          <ModalHost />

          {!isInitialized ? (
            <Center
              style={{
                height: '100dvh',
                width: '100vw',
                background: cssVar.colorBgContainer,
              }}
            >
              <Spin size="large" />
            </Center>
          ) : !user ? (
            <AuthPage />
          ) : (
            <div className="ds-app-shell" style={{ background: cssVar.colorBgContainer }}>
              {!isMobile && !sidebarCollapsed && (
                <div className="ds-sidebar-desktop ds-desktop-only">
                  <Sidebar
                    collapsed={false}
                    resolvedAppearance={resolvedAppearance}
                    onOpenSettings={openSettings}
                    onToggleCollapse={() => setSidebarCollapsed(true)}
                  />
                </div>
              )}

              <Drawer
                mask
                maskClosable
                noHeader
                open={isMobile && mobileNavOpen}
                placement="left"
                styles={{
                  backdrop: { background: 'rgba(15, 23, 42, 0.4)' },
                  panel: { padding: 0, background: cssVar.colorBgLayout },
                  bodyContent: { padding: 0, height: '100%' },
                }}
                width={300}
                zIndex={1200}
                onClose={() => setMobileNavOpen(false)}
              >
                <Sidebar
                  hideCollapse
                  collapsed={false}
                  resolvedAppearance={resolvedAppearance}
                  onNavigate={() => setMobileNavOpen(false)}
                  onOpenSettings={openSettings}
                  onToggleCollapse={() => setMobileNavOpen(false)}
                />
              </Drawer>

              <div className="ds-main-column" style={{ background: cssVar.colorBgContainer }}>
                <ChatHeader
                  isMobile={isMobile}
                  sidebarCollapsed={sidebarCollapsed || isMobile}
                  onExpandSidebar={() => {
                    if (isMobile) setMobileNavOpen(true);
                    else setSidebarCollapsed(false);
                  }}
                  onOpenMobileNav={() => setMobileNavOpen(true)}
                />

                {chatError && (
                  <div className="ds-message-column" style={{ paddingTop: 8 }}>
                    <Alert closable title={chatError} type="error" onClose={clearChatError} />
                  </div>
                )}

                <MessageList
                  appearance={resolvedAppearance}
                  artifactStatesByMessage={artifactStatesByMessage}
                  isBusy={isStreaming || isSending}
                  isLoading={isLoadingMessages}
                  messages={activeMessages}
                  sessionId={activeSessionId}
                  onEditAndResend={(messageId, nextContent) =>
                    editAndResend(messageId, nextContent)
                  }
                  onRegenerate={(messageId) => void regenerateMessage(messageId)}
                  onSaveArtifactState={(messageId, artifactIndex, state) =>
                    saveArtifactState(messageId, artifactIndex, state)
                  }
                  onSelectPrompt={(prompt) => setComposerDraft(prompt)}
                  onSendPrompt={(prompt) => sendMessage(prompt)}
                />

                <ChatComposer
                    activeSessionId={activeSessionId}
                    externalDraft={composerDraft}
                    isSending={isSending}
                    isStreaming={isStreaming}
                    onClearExternalDraft={() => setComposerDraft(undefined)}
                    onSend={(content, attachmentIds) => sendMessage(content, attachmentIds)}
                    onStop={() => stopGeneration()}
                  />
              </div>

              <SettingsModal open={settingsOpen} onClose={() => setSettingsOpen(false)} />
            </div>
          )}
        </TooltipGroup>
      </ThemeScope>
    </ConfigProvider>
  );
}

export default App;
