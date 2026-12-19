export type AllowedModel = 'deepseek-flash' | 'deepseek-v4-pro';
export type AllowedTheme = 'light' | 'dark' | 'auto';
export type AllowedReasoningEffort = 'low' | 'high' | 'max';

export type MessageRole = 'user' | 'assistant' | 'system';
export type MessageStatus = 'pending' | 'streaming' | 'completed' | 'canceled' | 'error';
export type ExportFormat = 'md' | 'docx' | 'pdf' | 'xlsx';

export interface UserSettings {
  theme?: AllowedTheme;
  default_model?: AllowedModel;
  default_thinking?: boolean;
  default_reasoning_effort?: AllowedReasoningEffort;
  [key: string]: unknown;
}

export interface UserResponse {
  id: string;
  username: string;
  email: string;
  has_custom_api_key: boolean;
  settings_json: UserSettings;
  created_at: string;
  updated_at: string;
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  user: UserResponse;
}

export interface RegisterRequest {
  username: string;
  email: string;
  password: string;
  invite_code?: string | null;
}

export interface LoginRequest {
  identifier: string;
  password: string;
}

export interface UserSettingsUpdate {
  custom_api_key?: string | null;
  theme?: AllowedTheme | null;
  default_model?: AllowedModel | null;
  default_thinking?: boolean | null;
  default_reasoning_effort?: AllowedReasoningEffort | null;
}

export interface SessionCreate {
  title?: string;
  model?: AllowedModel | null;
  thinking_enabled?: boolean | null;
  reasoning_effort?: AllowedReasoningEffort | null;
  system_prompt?: string | null;
}

export interface SessionUpdate {
  title?: string | null;
  model?: AllowedModel | null;
  thinking_enabled?: boolean | null;
  reasoning_effort?: AllowedReasoningEffort | null;
  system_prompt?: string | null;
}

export interface SessionResponse {
  id: string;
  user_id: string;
  title: string;
  model: AllowedModel;
  thinking_enabled: boolean;
  reasoning_effort: AllowedReasoningEffort;
  system_prompt: string | null;
  created_at: string;
  updated_at: string;
}

export interface MessageAttachmentRef {
  id: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
  kind: string;
  parse_status: string;
}


export interface ToolCallRecord {
  id: string;
  name: string;
  arguments?: string | Record<string, unknown> | null;
  round?: number;
  status?: string | null;
}

export type ToolFileRef = string | { path: string; size?: number; is_dir?: boolean };

export interface ToolResultRecord {
  tool_call_id?: string;
  id?: string;
  name?: string;
  ok?: boolean;
  result?: Record<string, unknown> | null;
  stdout?: string;
  stderr?: string;
  exit_code?: number;
  files?: ToolFileRef[];
  error?: string;
  duration_ms?: number;
  timed_out?: boolean;
  truncated?: boolean;
  round?: number;
}

export interface MessageResponse {
  id: string;
  session_id: string;
  user_id: string;
  role: MessageRole;
  content: string;
  reasoning_content: string;
  status: MessageStatus;
  model: string | null;
  error_message: string | null;
  attachments_json: MessageAttachmentRef[];
  tool_calls: ToolCallRecord[] | null;
  tool_results: ToolResultRecord[] | null;
  token_usage: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface ArtifactStateResponse {
  id: string;
  message_id: string;
  artifact_index: number;
  state_json: Record<string, unknown>;
  updated_at: string;
}

export interface ArtifactStateUpdate {
  artifact_index: number;
  state_json: Record<string, unknown>;
}

export interface SessionDetailResponse extends SessionResponse {
  messages: MessageResponse[];
  artifact_states: ArtifactStateResponse[];
}

export interface MessageCreate {
  content?: string;
  attachment_ids?: string[];
  model?: AllowedModel | null;
  thinking_enabled?: boolean | null;
  reasoning_effort?: AllowedReasoningEffort | null;
}

export interface EditResendRequest {
  content: string;
  attachment_ids?: string[] | null;
  model?: AllowedModel | null;
  thinking_enabled?: boolean | null;
  reasoning_effort?: AllowedReasoningEffort | null;
}

export interface RegenerateRequest {
  model?: AllowedModel | null;
  thinking_enabled?: boolean | null;
  reasoning_effort?: AllowedReasoningEffort | null;
}

export interface MessagePairResponse {
  user_message: MessageResponse;
  assistant_message: MessageResponse;
}

export interface StopResponse {
  message_id: string;
  status: string;
}

export interface AttachmentResponse {
  id: string;
  user_id: string;
  session_id: string | null;
  filename: string;
  mime_type: string;
  size_bytes: number;
  kind: string;
  parse_status: string;
  extracted_text: string | null;
  rendered_page_count: number;
  has_preview: boolean;
  created_at: string;
}

export interface ExportRequest {
  scope: 'message' | 'session';
  id: string;
  format: ExportFormat;
  include_reasoning?: boolean;
}

export interface SSEDeltaPayload {
  delta: string;
}

export interface SSEArtifactMetaPayload {
  index: number;
  title: string;
  type: string;
}

export interface SSESnapshotPayload {
  content: string;
  reasoning_content: string;
  status: MessageStatus;
  error_message: string | null;
  token_usage: Record<string, unknown> | null;
  tool_calls: ToolCallRecord[] | null;
  tool_results: ToolResultRecord[] | null;
}

export interface SSEDonePayload {
  status: 'completed';
  usage: Record<string, unknown> | null;
  content?: string;
  reasoning_content?: string;
  tool_calls?: ToolCallRecord[] | null;
  tool_results?: ToolResultRecord[] | null;
}

export interface SSECanceledPayload {
  status: 'canceled';
}

export interface SSEErrorPayload {
  status: 'error';
  message: string;
}
