# DeepSeek Chat Web

面向自托管部署的 DeepSeek 多轮对话 Web 应用（Phase 1），支持流式思维链展示、后台持久化生成与断线续传、多格式附件解析、HTML/SVG Artifact 预览以及会话导出。

## Phase 1 核心功能

- **多用户认证与配置**：支持注册/登录（JWT）、邀请码与注册开关、用户级加密存储个人 DeepSeek API Key。
- **多轮会话与流式对话**：支持 DeepSeek Chat / Reasoner 模型切换、思维链（Reasoning）折叠展示、停止生成、重新生成、编辑重发。
- **后台流式任务与断线续传**：基于后端任务注册表 + Redis Stream，页面刷新或网络波动后可通过 SSE 续接未完成的生成内容。
- **附件上传与解析**：支持图片、PDF、DOCX、XLSX、文本/代码文件上传与内容抽取（单文件上限可配置，默认 25 MB）。
- **Artifact 沙箱渲染**：识别并实时预览 HTML / SVG Artifact，支持状态持久化。
- **多格式导出**：支持将单条消息或完整会话导出为 Markdown、DOCX、PDF（内置 Noto CJK 中文字体）。

## 系统架构

```text
Browser
  │
  ▼ (80/443, SSE zero-buffering)
Host Nginx (deploy/host-nginx.conf.example)
  │
  ▼ (127.0.0.1:8088 -> container:80)
Frontend Container (Nginx 1.27 + React 19 / Vite 6 / @lobehub/ui)
  │  /api/* -> http://backend:8000 (SSE zero-buffering)
  ▼
Backend Container (FastAPI + Uvicorn 1 worker + Alembic)
  ├── PostgreSQL 16 (用户、会话、消息、附件元数据)
  ├── Redis 7 (SSE 流式缓冲与续传)
  └── /data/uploads (本地持久卷)
```

> 注：Phase 1 后端默认使用 `--workers 1`，以匹配进程内任务注册表并控制 2 vCPU / 3.6 GiB 宿主机的内存占用（四容器总内存上限约 1.66 GiB）。

## 本地开发

### 后端

```bash
cd backend
uv sync
# 启动前确保本地 PostgreSQL 与 Redis 已运行，并配置 DATABASE_URL / REDIS_URL
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 前端

```bash
cd frontend
npm ci
npm run dev
# 默认监听 http://localhost:5173，/api 自动代理至 http://localhost:8000
```

## 测试命令

### 后端测试

```bash
cd backend
uv run pytest
```

### 前端类型检查、测试与构建

```bash
cd frontend
npm run type-check
npm test
npm run build
```

## Docker Compose 部署

1. **准备环境变量**

   ```bash
   cp .env.example .env
   # 编辑 .env，务必修改 POSTGRES_PASSWORD、JWT_SECRET、DEEPSEEK_API_KEY 和 CORS_ORIGINS
   ```

2. **构建并启动服务**

   ```bash
   docker compose up -d --build
   ```

   后端容器启动时会自动执行 `alembic upgrade head`，然后启动 Uvicorn。

3. **检查服务状态**

   ```bash
   docker compose ps
   curl -fsS http://127.0.0.1:8088/api/health
   ```

4. **配置宿主机 Nginx 反向代理（推荐）**

   参考 [deploy/host-nginx.conf.example](deploy/host-nginx.conf.example) 将域名流量反代至 `http://127.0.0.1:8088`，并保持 `proxy_buffering off` 与 `proxy_read_timeout 3600s` 以确保 SSE 流式输出零缓冲。

5. **常用运维命令**

   ```bash
   docker compose logs -f backend
   docker compose restart backend
   docker compose down
   ```
