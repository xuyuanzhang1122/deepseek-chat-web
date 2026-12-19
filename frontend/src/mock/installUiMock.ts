import { useAuthStore } from '../store/authStore';
import { useChatStore } from '../store/chatStore';
import {
  MOCK_MESSAGES,
  MOCK_SESSIONS,
  MOCK_USER,
  isUiMockEnabled,
  uiMockMode,
} from './uiMockData';

/** Seed in-memory stores for visual QA. No network, no secrets. */
export function installUiMock(): boolean {
  if (!isUiMockEnabled()) return false;

  const mode = uiMockMode();

  if (mode === 'login') {
    useAuthStore.setState({
      user: null,
      token: null,
      theme: 'light',
      isLoading: false,
      isInitialized: true,
      error: null,
    });
    return true;
  }

  useAuthStore.setState({
    user: MOCK_USER,
    token: 'mock-token',
    theme: 'light',
    isLoading: false,
    isInitialized: true,
    error: null,
    fetchMe: async () => {
      useAuthStore.setState({
        user: MOCK_USER,
        token: 'mock-token',
        theme: MOCK_USER.settings_json.theme ?? 'light',
        isInitialized: true,
        isLoading: false,
        error: null,
      });
    },
    updateSettings: async (payload) => {
      const current = useAuthStore.getState().user ?? MOCK_USER;
      const next = {
        ...current,
        settings_json: {
          ...current.settings_json,
          ...(payload.theme ? { theme: payload.theme } : {}),
          ...(payload.default_model ? { default_model: payload.default_model } : {}),
          ...(payload.default_thinking !== undefined && payload.default_thinking !== null
            ? { default_thinking: payload.default_thinking }
            : {}),
          ...(payload.default_reasoning_effort
            ? { default_reasoning_effort: payload.default_reasoning_effort }
            : {}),
        },
        has_custom_api_key:
          payload.custom_api_key === ''
            ? false
            : payload.custom_api_key
              ? true
              : current.has_custom_api_key,
        updated_at: new Date().toISOString(),
      };
      useAuthStore.setState({
        user: next,
        theme: next.settings_json.theme ?? useAuthStore.getState().theme,
      });
      return next;
    },
    logout: async () => {
      useAuthStore.setState({
        user: null,
        token: null,
        isInitialized: true,
      });
    },
  });

  useChatStore.setState({
    sessions: MOCK_SESSIONS,
    activeSessionId: MOCK_SESSIONS[0].id,
    messagesBySession: {
      [MOCK_SESSIONS[0].id]: MOCK_MESSAGES,
    },
    isLoadingSessions: false,
    isLoadingMessages: false,
    isSending: false,
    error: null,
    model: 'deepseek-flash',
    thinkingEnabled: true,
    reasoningEffort: 'high',
    fetchSessions: async () => {
      useChatStore.setState({
        sessions: MOCK_SESSIONS,
        isLoadingSessions: false,
      });
    },
    sendMessage: async () => undefined,
    stopGeneration: async () => undefined,
    regenerateMessage: async () => undefined,
    editAndResend: async () => undefined,
    saveArtifactState: async () => undefined,
    disconnectAllStreams: () => undefined,
    syncDefaultsFromUser: () => undefined,
    selectSession: async (sessionId: string) => {
      useChatStore.setState({
        activeSessionId: sessionId,
        isLoadingMessages: false,
        messagesBySession: {
          ...useChatStore.getState().messagesBySession,
          [sessionId]:
            useChatStore.getState().messagesBySession[sessionId] ??
            (sessionId === MOCK_SESSIONS[0].id ? MOCK_MESSAGES : []),
        },
      });
    },
    createSession: async () => MOCK_SESSIONS[0],
  });

  // Prevent real /api calls during mock screenshots
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    if (url.includes('/api/')) {
      return new Response(JSON.stringify({ detail: 'ui mock: network disabled' }), {
        status: 499,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return originalFetch(input, init);
  };

  return true;
}
