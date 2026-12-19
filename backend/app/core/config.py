from functools import lru_cache
import json

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/deepseek_chat"
    REDIS_URL: str = "redis://localhost:6379/0"

    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"

    JWT_SECRET: str = "change-me-in-production-jwt-secret"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 10080  # 7 days

    REGISTRATION_ENABLED: bool = True
    INVITE_CODE: str | None = None

    UPLOAD_DIR: str = "/data/uploads"
    MAX_UPLOAD_MB: int = 25
    # Conversation sandbox workspaces; default under UPLOAD_DIR/workspaces
    WORKSPACE_DIR: str = ""

    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"

    # Phase 2 command sandbox
    # local|bwrap: in-process (tests / box). docker: docker CLI on same host.
    # runner: HTTP to sandbox-runner sidecar (recommended in compose; owns docker.sock).
    SANDBOX_BACKEND: str = "local"
    SANDBOX_RUNNER_URL: str = ""
    SANDBOX_RUNNER_TOKEN: str = ""
    SANDBOX_DOCKER_IMAGE: str = "python:3.12-slim"
    SANDBOX_MAX_CONCURRENT: int = 2
    SANDBOX_TIMEOUT_SEC: int = 30
    SANDBOX_MEMORY_MB: int = 256
    SANDBOX_CPUS: float = 0.5
    SANDBOX_PIDS_LIMIT: int = 64
    SANDBOX_MAX_OUTPUT_BYTES: int = 65536
    SANDBOX_MAX_FILE_BYTES: int = 1048576
    SANDBOX_MAX_TOOL_ROUNDS: int = 8
    # Per-session workspace disk budget (bytes) enforced by the runner watchdog.
    SANDBOX_WORKSPACE_MAX_BYTES: int = 67108864
    # Allow the local backend to run without bubblewrap (plain host subprocess).
    # Tests only; never enable in production.
    SANDBOX_ALLOW_UNSANDBOXED: bool = False

    @property
    def cors_origins_list(self) -> list[str]:
        raw = self.CORS_ORIGINS.strip()
        if not raw:
            return []
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(origin).strip() for origin in parsed if str(origin).strip()]
            except json.JSONDecodeError:
                pass
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
