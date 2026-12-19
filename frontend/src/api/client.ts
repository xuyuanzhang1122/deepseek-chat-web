import type {
  ArtifactStateResponse,
  ArtifactStateUpdate,
  AttachmentResponse,
  AuthTokenResponse,
  EditResendRequest,
  ExportRequest,
  LoginRequest,
  MessageCreate,
  MessagePairResponse,
  RegenerateRequest,
  RegisterRequest,
  SessionCreate,
  SessionDetailResponse,
  SessionResponse,
  SessionUpdate,
  StopResponse,
  UserResponse,
  UserSettingsUpdate,
} from '../types/api';

const TOKEN_STORAGE_KEY = 'deepseek_chat_token';

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

type UnauthorizedHandler = () => void;
let unauthorizedHandler: UnauthorizedHandler | null = null;

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler;
}

export function getAuthToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string | null): void {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors in restricted environments
  }
}

async function parseErrorDetail(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as { detail?: unknown };
    if (typeof data.detail === 'string') {
      return data.detail;
    }
    if (Array.isArray(data.detail)) {
      return data.detail
        .map((item) => {
          if (typeof item === 'object' && item !== null && 'msg' in item) {
            return String((item as { msg: unknown }).msg);
          }
          return String(item);
        })
        .join('; ');
    }
  } catch {
    // Fall back to statusText
  }
  return response.statusText || `HTTP ${response.status}`;
}

function buildAuthHeaders(extra?: HeadersInit, skipAuth = false): Headers {
  const headers = new Headers(extra);
  if (!skipAuth) {
    const token = getAuthToken();
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }
  }
  return headers;
}

export interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown;
  skipAuth?: boolean;
  skipUnauthorizedRedirect?: boolean;
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, headers: extraHeaders, skipAuth, skipUnauthorizedRedirect, ...rest } = options;
  const headers = buildAuthHeaders(extraHeaders, skipAuth);

  let serializedBody: BodyInit | undefined;
  if (body instanceof FormData) {
    serializedBody = body;
  } else if (body !== undefined) {
    if (!headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }
    serializedBody = JSON.stringify(body);
  }

  const response = await fetch(path, {
    ...rest,
    headers,
    body: serializedBody,
  });

  if (response.status === 401) {
    const detail = await parseErrorDetail(response);
    if (!skipUnauthorizedRedirect) {
      setAuthToken(null);
      unauthorizedHandler?.();
    }
    throw new ApiError(401, detail);
  }

  if (!response.ok) {
    const detail = await parseErrorDetail(response);
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

function extractFilenameFromDisposition(disposition: string | null, fallback: string): string {
  if (!disposition) return fallback;
  const utf8Match = /filename\*=UTF-8''([^;\n]+)/i.exec(disposition);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1].trim());
    } catch {
      // Fall through
    }
  }
  const asciiMatch = /filename="?([^";\n]+)"?/i.exec(disposition);
  if (asciiMatch?.[1]) {
    return asciiMatch[1].trim();
  }
  return fallback;
}

export async function apiFetchBlob(
  path: string,
  options: RequestOptions = {},
): Promise<{ blob: Blob; filename: string; contentType: string }> {
  const { body, headers: extraHeaders, skipAuth, skipUnauthorizedRedirect, ...rest } = options;
  const headers = buildAuthHeaders(extraHeaders, skipAuth);

  let serializedBody: BodyInit | undefined;
  if (body instanceof FormData) {
    serializedBody = body;
  } else if (body !== undefined) {
    if (!headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }
    serializedBody = JSON.stringify(body);
  }

  const response = await fetch(path, {
    ...rest,
    headers,
    body: serializedBody,
  });

  if (response.status === 401) {
    const detail = await parseErrorDetail(response);
    if (!skipUnauthorizedRedirect) {
      setAuthToken(null);
      unauthorizedHandler?.();
    }
    throw new ApiError(401, detail);
  }

  if (!response.ok) {
    const detail = await parseErrorDetail(response);
    throw new ApiError(response.status, detail);
  }

  const blob = await response.blob();
  const filename = extractFilenameFromDisposition(
    response.headers.get('Content-Disposition'),
    'download',
  );
  const contentType = response.headers.get('Content-Type') || blob.type || 'application/octet-stream';

  return { blob, filename, contentType };
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Cache of authenticated image preview blob URLs with ref-counting for clean revocation
const previewBlobUrlCache = new Map<string, string>();
const previewRefCounts = new Map<string, number>();
const previewInFlight = new Map<string, Promise<string>>();

export async function getAuthenticatedPreviewUrl(fileId: string): Promise<string> {
  const cached = previewBlobUrlCache.get(fileId);
  if (cached) {
    previewRefCounts.set(fileId, (previewRefCounts.get(fileId) ?? 0) + 1);
    return cached;
  }

  const inflight = previewInFlight.get(fileId);
  if (inflight) {
    const url = await inflight;
    previewRefCounts.set(fileId, (previewRefCounts.get(fileId) ?? 0) + 1);
    return url;
  }

  const promise = apiFetchBlob(`/api/files/${encodeURIComponent(fileId)}/preview`, {
    method: 'GET',
  })
    .then(({ blob }) => {
      const url = URL.createObjectURL(blob);
      previewBlobUrlCache.set(fileId, url);
      previewRefCounts.set(fileId, (previewRefCounts.get(fileId) ?? 0) + 1);
      return url;
    })
    .finally(() => {
      previewInFlight.delete(fileId);
    });

  previewInFlight.set(fileId, promise);
  return promise;
}

export function releaseAuthenticatedPreviewUrl(fileId: string): void {
  const count = previewRefCounts.get(fileId) ?? 0;
  if (count <= 1) {
    previewRefCounts.delete(fileId);
    const url = previewBlobUrlCache.get(fileId);
    if (url) {
      URL.revokeObjectURL(url);
      previewBlobUrlCache.delete(fileId);
    }
  } else {
    previewRefCounts.set(fileId, count - 1);
  }
}

export function revokePreviewCache(): void {
  for (const url of previewBlobUrlCache.values()) {
    URL.revokeObjectURL(url);
  }
  previewBlobUrlCache.clear();
  previewRefCounts.clear();
  previewInFlight.clear();
}

// --- Typed API Endpoints ---

export const authApi = {
  register(payload: RegisterRequest): Promise<AuthTokenResponse> {
    return apiFetch<AuthTokenResponse>('/api/auth/register', {
      method: 'POST',
      body: payload,
      skipAuth: true,
      skipUnauthorizedRedirect: true,
    });
  },

  login(payload: LoginRequest): Promise<AuthTokenResponse> {
    return apiFetch<AuthTokenResponse>('/api/auth/login', {
      method: 'POST',
      body: payload,
      skipAuth: true,
      skipUnauthorizedRedirect: true,
    });
  },

  getMe(): Promise<UserResponse> {
    return apiFetch<UserResponse>('/api/auth/me', { method: 'GET' });
  },

  logout(): Promise<{ ok: boolean }> {
    return apiFetch<{ ok: boolean }>('/api/auth/logout', { method: 'POST' });
  },

  updateSettings(payload: UserSettingsUpdate): Promise<UserResponse> {
    return apiFetch<UserResponse>('/api/auth/settings', {
      method: 'PUT',
      body: payload,
    });
  },
};

export const sessionsApi = {
  list(q?: string): Promise<SessionResponse[]> {
    const query = q && q.trim() ? `?q=${encodeURIComponent(q.trim())}` : '';
    return apiFetch<SessionResponse[]>(`/api/sessions${query}`, { method: 'GET' });
  },

  create(payload: SessionCreate = {}): Promise<SessionResponse> {
    return apiFetch<SessionResponse>('/api/sessions', {
      method: 'POST',
      body: payload,
    });
  },

  get(sessionId: string): Promise<SessionDetailResponse> {
    return apiFetch<SessionDetailResponse>(`/api/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'GET',
    });
  },

  update(sessionId: string, payload: SessionUpdate): Promise<SessionResponse> {
    return apiFetch<SessionResponse>(`/api/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'PATCH',
      body: payload,
    });
  },

  delete(sessionId: string): Promise<void> {
    return apiFetch<void>(`/api/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'DELETE',
    });
  },
};

export const messagesApi = {
  create(sessionId: string, payload: MessageCreate): Promise<MessagePairResponse> {
    return apiFetch<MessagePairResponse>(
      `/api/sessions/${encodeURIComponent(sessionId)}/messages`,
      {
        method: 'POST',
        body: payload,
      },
    );
  },

  stop(messageId: string): Promise<StopResponse> {
    return apiFetch<StopResponse>(`/api/messages/${encodeURIComponent(messageId)}/stop`, {
      method: 'POST',
    });
  },

  regenerate(messageId: string, payload?: RegenerateRequest): Promise<MessagePairResponse> {
    return apiFetch<MessagePairResponse>(
      `/api/messages/${encodeURIComponent(messageId)}/regenerate`,
      {
        method: 'POST',
        body: payload ?? {},
      },
    );
  },

  editAndResend(messageId: string, payload: EditResendRequest): Promise<MessagePairResponse> {
    return apiFetch<MessagePairResponse>(
      `/api/messages/${encodeURIComponent(messageId)}/edit-resend`,
      {
        method: 'POST',
        body: payload,
      },
    );
  },

  saveArtifactState(
    messageId: string,
    payload: ArtifactStateUpdate,
  ): Promise<ArtifactStateResponse> {
    return apiFetch<ArtifactStateResponse>(
      `/api/messages/${encodeURIComponent(messageId)}/artifact-state`,
      {
        method: 'PUT',
        body: payload,
      },
    );
  },
};

export const filesApi = {
  upload(file: File, sessionId?: string | null): Promise<AttachmentResponse> {
    const formData = new FormData();
    formData.append('file', file);
    if (sessionId) {
      formData.append('session_id', sessionId);
    }
    return apiFetch<AttachmentResponse>('/api/files', {
      method: 'POST',
      body: formData,
    });
  },

  async download(fileId: string, fallbackName = 'file'): Promise<void> {
    const { blob, filename } = await apiFetchBlob(`/api/files/${encodeURIComponent(fileId)}`, {
      method: 'GET',
    });
    triggerBlobDownload(blob, filename || fallbackName);
  },

  getPreviewUrl(fileId: string): Promise<string> {
    return getAuthenticatedPreviewUrl(fileId);
  },
};

export const exportApi = {
  async exportContent(
    payload: ExportRequest,
  ): Promise<{ blob: Blob; filename: string; contentType: string }> {
    const res = await apiFetchBlob('/api/export', {
      method: 'POST',
      body: payload,
    });
    const filename =
      res.filename && res.filename !== 'download' ? res.filename : `export.${payload.format}`;
    return {
      ...res,
      filename,
    };
  },

  async exportAndDownload(payload: ExportRequest): Promise<void> {
    const { blob, filename } = await this.exportContent(payload);
    triggerBlobDownload(blob, filename);
  },
};
