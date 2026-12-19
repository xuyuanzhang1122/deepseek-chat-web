# Phase 2 Command Sandbox

## Design

The chat backend never mounts the host Docker socket. A dedicated `sandbox-runner` service owns `/var/run/docker.sock` and exposes a minimal authenticated HTTP API (`POST /v1/run`, `GET /healthz`) on the internal Compose network. The backend calls it with `SANDBOX_BACKEND=runner`.

Tradeoff vs mounting the socket on the backend: a compromised backend process cannot create arbitrary host containers; it can only ask the runner to execute constrained jobs under the shared uploads volume.

Local tests use `SANDBOX_BACKEND=local`. The local backend runs under bubblewrap. It only runs a plain (unsandboxed) host subprocess when `SANDBOX_ALLOW_UNSANDBOXED=1` is set, which is meant for tests. An unknown `SANDBOX_BACKEND`, or a runner failure, returns an error and never falls back to running code on the backend host.

## Bind-mount path translation

The runner sees session workspaces at `/data/uploads/workspaces/{user_id}/{session_id}`, but the Docker daemon resolves `--mount type=bind,source=...` on the **host**. With the named volume `uploads`, the host path is the volume mountpoint, e.g. `/var/lib/docker/volumes/deepseek-chat-web_uploads/_data`.

The runner therefore:

1. validates `workspace_path` inside the container: it must resolve under `SANDBOX_ALLOWED_ROOT` (`/data/uploads/workspaces`), must not be a symlink, must be exactly `{user_id}/{session_id}` below that root, and must be an existing directory;
2. translates it to the host: `SANDBOX_HOST_ROOT/<user_id>/<session_id>`, or, if only `SANDBOX_HOST_UPLOADS_ROOT` is set, `<SANDBOX_HOST_UPLOADS_ROOT>/<SANDBOX_ALLOWED_ROOT relative to SANDBOX_CONTAINER_UPLOADS_ROOT>/<user_id>/<session_id>`;
3. rejects the job if the translated path is not strictly inside the host root.

If neither host root variable is set, the runner refuses to start.

## Permissions

The backend runs as root and `/data/uploads` is root-owned `0755`. Jobs run as `65534:65534`, so `session_workspace()` sets the session directory (and its subdirectories) to `0777` and its files to be writable by others, and `write_file` writes `0666` files. Only the per-session directory is opened up; `/data/uploads`, `workspaces/` and `workspaces/{user_id}/` keep their modes. After each job the runner and backend drop symlinks and special files left in the workspace and make regular files readable (`0644` or more), so generated files can be listed and downloaded.

## Isolation (Docker jobs)

- image pinned by runner config `SANDBOX_DOCKER_IMAGE`; `docker_image` in the request is ignored
- memory / cpu / pids / timeout / output limits clamped to the runner's configured ceilings
- `--network none`
- `--cap-drop ALL`, `--security-opt no-new-privileges`
- `--read-only` rootfs + `noexec,nosuid,nodev` tmpfs `/tmp`
- non-root `65534:65534`
- bind-mount only that conversation workspace (host path, see above)
- wall-clock timeout (`timeout` inside the container plus an outer deadline); each job container has a unique `--name ds-sbx-...` and is force-removed on timeout, output overflow, disk overflow, cancellation or error; leftovers labelled `deepseek-chat.sandbox=1` are removed when the runner starts
- stdout/stderr are capped while being read; a job that exceeds the output cap is stopped
- workspace disk budget: `ulimit -f` caps any single file, and a watchdog polls workspace size/file count and stops the job when `SANDBOX_WORKSPACE_MAX_BYTES` (default 64 MiB) or `SANDBOX_WORKSPACE_MAX_FILES` (default 2000) is exceeded. Docker cannot put a size limit on a bind mount, and a hard quota would need host filesystem support (e.g. XFS project quotas), so this is a polling limit: a job can briefly exceed it between checks.
- concurrency semaphore in the backend and in the runner (default 2)
- `SANDBOX_RUNNER_TOKEN` must be non-empty and not `change-me-sandbox-token`; otherwise the runner refuses to start and rejects jobs, and the backend refuses to call it

## Deploy notes (ds-chat-host)

1. In `.env`, set a strong `SANDBOX_RUNNER_TOKEN` (e.g. `openssl rand -hex 32`), shared by backend + runner.
2. Find the uploads volume host path and put it in `.env`:
   `docker volume inspect deepseek-chat-web_uploads --format '{{ .Mountpoint }}'`
   → `SANDBOX_HOST_UPLOADS_ROOT=/var/lib/docker/volumes/deepseek-chat-web_uploads/_data`
3. Pre-pull `python:3.12-slim` (or your `SANDBOX_DOCKER_IMAGE`) and make sure the `sandbox-runner` image contains the `docker` CLI.
4. `docker compose up -d --build`. The runner needs Docker socket access; the backend does not.
5. Check `docker compose ps` (runner healthy) and run a chat that uses `run_python`; the job container should mount the session directory under the volume mountpoint, and files it writes should show up in `GET /api/sessions/{id}/workspace`.
6. Memory budget: postgres 512m + redis 256m + backend 768m + frontend 128m + runner 256m + sandbox containers ≤256m each (max 2). Leave headroom on 3.6 GiB.

## Tools

`run_python`, `run_shell`, `list_files`, `read_file`, `write_file`. They are advertised in the system prompt and in the OpenAI-compatible `tools` array. Tool results report `files` as `[{"path": ...}]`.
