import { create } from 'zustand';
import {
  ApiError,
  authApi,
  getAuthToken,
  revokePreviewCache,
  setAuthToken,
  setUnauthorizedHandler,
} from '../api/client';
import type {
  AllowedTheme,
  LoginRequest,
  RegisterRequest,
  UserResponse,
  UserSettingsUpdate,
} from '../types/api';

const LOCAL_THEME_KEY = 'deepseek_chat_theme';

function loadInitialTheme(): AllowedTheme {
  try {
    const saved = localStorage.getItem(LOCAL_THEME_KEY);
    if (saved === 'light' || saved === 'dark' || saved === 'auto') {
      return saved;
    }
  } catch {
    // Ignore storage errors
  }
  return 'light';
}

function persistLocalTheme(theme: AllowedTheme): void {
  try {
    localStorage.setItem(LOCAL_THEME_KEY, theme);
  } catch {
    // Ignore storage errors
  }
}

export interface AuthState {
  user: UserResponse | null;
  token: string | null;
  theme: AllowedTheme;
  isLoading: boolean;
  isInitialized: boolean;
  error: string | null;

  clearError: () => void;
  setThemeLocal: (theme: AllowedTheme) => void;
  login: (payload: LoginRequest) => Promise<void>;
  register: (payload: RegisterRequest) => Promise<void>;
  logout: () => Promise<void>;
  fetchMe: () => Promise<void>;
  updateSettings: (payload: UserSettingsUpdate) => Promise<UserResponse>;
  forceSignOut: () => void;
}

export const useAuthStore = create<AuthState>((set, get) => ({
  user: null,
  token: getAuthToken(),
  theme: loadInitialTheme(),
  isLoading: false,
  isInitialized: false,
  error: null,

  clearError: () => set({ error: null }),

  setThemeLocal: (theme) => {
    persistLocalTheme(theme);
    set({ theme });
  },

  login: async (payload) => {
    set({ isLoading: true, error: null });
    try {
      const res = await authApi.login(payload);
      setAuthToken(res.access_token);
      const userTheme = res.user.settings_json?.theme ?? get().theme;
      persistLocalTheme(userTheme);
      set({
        token: res.access_token,
        user: res.user,
        theme: userTheme,
        isLoading: false,
        isInitialized: true,
        error: null,
      });
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : '登录失败，请稍后重试';
      set({ isLoading: false, error: message });
      throw err;
    }
  },

  register: async (payload) => {
    set({ isLoading: true, error: null });
    try {
      const res = await authApi.register(payload);
      setAuthToken(res.access_token);
      const userTheme = res.user.settings_json?.theme ?? get().theme;
      persistLocalTheme(userTheme);
      set({
        token: res.access_token,
        user: res.user,
        theme: userTheme,
        isLoading: false,
        isInitialized: true,
        error: null,
      });
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : '注册失败，请稍后重试';
      set({ isLoading: false, error: message });
      throw err;
    }
  },

  logout: async () => {
    try {
      if (get().token) {
        await authApi.logout();
      }
    } catch {
      // Stateless JWT: proceed with client-side cleanup regardless
    } finally {
      setAuthToken(null);
      revokePreviewCache();
      set({
        user: null,
        token: null,
        error: null,
        isInitialized: true,
      });
    }
  },

  fetchMe: async () => {
    const token = getAuthToken();
    if (!token) {
      set({ user: null, token: null, isInitialized: true, isLoading: false });
      return;
    }
    set({ isLoading: true, token });
    try {
      const user = await authApi.getMe();
      const userTheme = user.settings_json?.theme ?? get().theme;
      persistLocalTheme(userTheme);
      set({
        user,
        token,
        theme: userTheme,
        isLoading: false,
        isInitialized: true,
        error: null,
      });
    } catch {
      setAuthToken(null);
      set({
        user: null,
        token: null,
        isLoading: false,
        isInitialized: true,
      });
    }
  },

  updateSettings: async (payload) => {
    const updated = await authApi.updateSettings(payload);
    const nextTheme = updated.settings_json?.theme ?? get().theme;
    persistLocalTheme(nextTheme);
    set({
      user: updated,
      theme: nextTheme,
    });
    return updated;
  },

  forceSignOut: () => {
    setAuthToken(null);
    revokePreviewCache();
    set({
      user: null,
      token: null,
      isInitialized: true,
      isLoading: false,
    });
  },
}));

// Wire 401 handler from API client into authStore
setUnauthorizedHandler(() => {
  useAuthStore.getState().forceSignOut();
});
