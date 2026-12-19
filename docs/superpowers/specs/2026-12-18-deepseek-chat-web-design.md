# DeepSeek Chat Web — Phase 1 Design Specification

Date: 2026-12-18
Status: Approved for Phase 1 Implementation
Target Host: Ubuntu 2 vCPU / 3.6 GiB RAM (Docker Compose + existing Nginx reverse proxy)

## 1. Goals & Scope
Build a minimalist, elegant, full-featured multimodal AI chat web application powered by the DeepSeek API suite:
1. **Smooth Streaming & Scroll Anchoring**: SSE streaming with `requestAnimationFrame` batched rendering and a stick-to-bottom state machine (auto-follows while pinned, unpins immediately on user upward scroll with a floating "回到底部" button).
2. **Backend-Managed Resumable Streaming (Disconnect Recovery)**: Generation runs in backend async tasks decoupled from HTTP connections. Incremental chunks are written to Redis Streams and periodically persisted to PostgreSQL. Reloading or closing/reopening the browser seamlessly replays missed chunks via `Last-Event-ID` and resumes live streaming.
3. **Full Multimodal & File Processing**: Native DeepSeek vision (`deepseek-flash` default, `deepseek-v4-pro` selectable, thinking mode toggle + effort `low`/`high`/`max`), document/code parsing (PDF text + automatic page-to-PNG fallback for scanned PDFs, DOCX, XLSX/CSV, Markdown, source code), and export to Markdown, Word (`.docx`), PDF (`.pdf` with CJK support), and Excel (`.xlsx`).
4. **Independent Multi-User Accounts & Security**: Email/username registration & login (bcrypt + JWT), optional `REGISTRATION_ENABLED` & `INVITE_CODE` gates, optional per-user DeepSeek API key override, strict `user_id` ownership isolation on all endpoints and authenticated file storage.
5. **Inline Interactive Artifacts**: Sandboxed `iframe` rendering for ```artifact-html``` and ```artifact-svg``` blocks with auto-resize, preview/source toggle, fullscreen modal, persistent widget state (`PUT /api/messages/{id}/artifact-state`), and follow-up prompt dispatch (`postMessage` `send_prompt`).
6. **Phase 2 Readiness (Command Sandbox)**: Reserve `tool_calls` and `tool_results` JSONB columns on `messages` and SSE event types `tool_call` / `tool_result` so Phase 2 sandbox execution plugs in without schema or protocol redesign.

## 2. System Architecture
- **Frontend**: React 19 + TypeScript + Vite + `@lobehub/ui` + Zustand. Served via Nginx inside Docker (reverse-proxying `/api/` with `proxy_buffering off`, `proxy_cache off`, `proxy_read_timeout 3600s`).
- **Backend**: Python 3.12 + FastAPI + async SQLAlchemy 2.x + Alembic + PostgreSQL 16 + Redis 7 (`redis.asyncio`).
- **Storage**: Authenticated local disk volume `/data/uploads/{user_id}/{file_id}_{safe_name}` (never exposed as public static).

## 3. Data Model (PostgreSQL)
- `users`: `id (UUID)`, `username (unique)`, `email (unique)`, `password_hash`, `custom_api_key_encrypted (nullable)`, `settings_json (JSONB)`, `created_at`, `updated_at`
- `sessions`: `id (UUID)`, `user_id (FK users)`, `title`, `model`, `thinking_enabled (bool)`, `reasoning_effort (str)`, `system_prompt (nullable)`, `created_at`, `updated_at`
- `messages`: `id (UUID)`, `session_id (FK sessions)`, `user_id (FK users)`, `role (user|assistant|system)`, `content (text)`, `reasoning_content (text)`, `status (pending|streaming|completed|canceled|error)`, `model (nullable)`, `error_message (nullable)`, `attachments_json (JSONB)`, `tool_calls (JSONB, nullable — Phase 2)`, `tool_results (JSONB, nullable — Phase 2)`, `token_usage (JSONB, nullable)`, `created_at`, `updated_at`
- `attachments`: `id (UUID)`, `user_id (FK users)`, `session_id (nullable)`, `filename`, `mime_type`, `size_bytes`, `storage_path`, `kind (image|document|code)`, `parse_status (ready|failed)`, `extracted_text (text, nullable)`, `rendered_page_paths (JSONB, nullable)`, `deepseek_file_id (nullable)`, `created_at`
- `artifact_states`: `id (UUID)`, `message_id (FK messages)`, `user_id (FK users)`, `artifact_index (int)`, `state_json (JSONB)`, `updated_at`, unique constraint on `(message_id, artifact_index)`

## 4. Resumable Streaming Protocol
1. `POST /api/sessions/{session_id}/messages` validates ownership, persists the `user` message and an `assistant` message with `status="streaming"`, spawns a background `asyncio.Task` tracked in an in-process task registry + Redis cancel flag, and returns `{ user_message, assistant_message }` immediately.
2. The background task streams from DeepSeek (`POST /chat/completions`, `stream=True`), emitting events to Redis Stream `stream:msg:{message_id}` (TTL 24h):
   - `reasoning_delta`: `{ delta }`
   - `content_delta`: `{ delta }`
   - `artifact_meta`: `{ index, title, type }`
   - `tool_call` / `tool_result`: reserved for Phase 2
   - `done`: `{ status: "completed", usage }`
   - `canceled`: `{ status: "canceled" }`
   - `error`: `{ status: "error", message }`
3. Every ~500ms (and on terminal event), the task flushes accumulated `content` and `reasoning_content` to PostgreSQL.
4. `GET /api/messages/{message_id}/stream` accepts `Last-Event-ID` header or `?last_event_id=` query param:
   - Verifies `message.user_id == current_user.id`.
   - If the message is already terminal in PostgreSQL and no unseen Redis events remain, emits a `snapshot` event + terminal `done`/`canceled`/`error` event immediately.
   - Otherwise replays all Redis Stream entries after `last_event_id` (default `0-0`), then tails live entries with `XREAD BLOCK` until a terminal event arrives.
5. `POST /api/messages/{message_id}/stop` sets a Redis cancel key and cancels the local task; the task catches cancellation, flushes partial output to PostgreSQL with `status="canceled"`, and appends a `canceled` event to the Redis Stream.

## 5. DeepSeek API Integration
- Base URL: `https://api.deepseek.com`
- Default model: `deepseek-flash`; selectable: `deepseek-v4-pro`.
- Thinking mode: `extra_body={"thinking": {"type": "enabled"|"disabled"}}`, optional `reasoning_effort` (`low`|`high`|`max`).
- Multimodal vision: OpenAI-compatible `content` array with `image_url` data URLs (`detail: "auto"` or `"original"`) and optional DeepSeek Files API (`POST /v1/files`) helper.
- System prompt instructs the model to use ```artifact-html``` or ```artifact-svg``` (with optional first-line JSON comment `<!-- {"title": "...", "type": "html"} -->`) when interactive calculators, charts, checklists, or visual demos are helpful, and documents the `window.__ARTIFACT_STATE__` / `window.parent.postMessage` bridge.

## 6. File Processing & Export
- Upload: `POST /api/files` (max 25MB), authenticated download: `GET /api/files/{id}` and `GET /api/files/{id}/preview`.
- Parsers:
  - Images (`image/jpeg`, `image/png`, `image/gif`, `image/webp`): validated via Pillow, served via auth endpoint, passed natively to DeepSeek vision.
  - PDF (`pymupdf` / `fitz`): extracts text per page; if a page has very little text (<40 chars) or is scanned, renders up to 5 pages as PNGs under `/data/uploads/{user_id}/pages/` and passes them as vision inputs to DeepSeek.
  - DOCX (`python-docx`): extracts paragraphs and tables.
  - XLSX/CSV (`openpyxl` / `csv`): extracts sheet names and markdown-formatted tables.
  - Markdown & source code: UTF-8 decoded with line/size guard.
- Export: `POST /api/export` (`{ scope: "message"|"session", id, format: "md"|"docx"|"pdf"|"xlsx" }`):
  - `md`: clean Markdown document.
  - `docx`: formatted Word document via `python-docx`.
  - `pdf`: CJK-capable PDF via `fpdf2` / `reportlab` using Noto Sans/Serif CJK font (installed in Docker image and box).
  - `xlsx`: extracts Markdown tables (or structured message rows if no tables) into `openpyxl` workbook.

## 7. Frontend Architecture (`@lobehub/ui`)
- Minimalist layout: collapsible left sidebar (new chat, search, session list with rename/delete, theme toggle, user settings modal), main chat area (model selector, thinking toggle & effort selector, export menu, message list with reasoning collapse, markdown + code highlight, inline `ArtifactRenderer`, regenerate/edit-resend, stop button), bottom composer (drag/drop/paste/click file upload, attachment chips with parse status & thumbnails).
- Stick-to-bottom hook (`useStickToBottom`) + `requestAnimationFrame` token batching + automatic SSE resume on reload when latest assistant message has `status === "streaming"`.
- `ArtifactRenderer`: sandboxed `iframe` (`sandbox="allow-scripts"`), auto-height via `ResizeObserver` + `postMessage`, Preview/Source toggle, fullscreen expand, persistent state sync to `PUT /api/messages/{id}/artifact-state`, and `send_prompt` follow-up dispatch.

## 8. Security & Testing
- No secrets in repo; `.env.example` documents all configuration.
- Per-user API key encrypted at rest using Fernet derived from `JWT_SECRET` / `ENCRYPTION_KEY`.
- All automated tests (pytest + vitest) mock DeepSeek HTTP calls — zero live API calls in automated tests.
