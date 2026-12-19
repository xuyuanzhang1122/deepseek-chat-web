from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.export import router as export_router
from app.api.files import router as files_router
from app.api.messages import router as messages_router
from app.api.sessions import router as sessions_router
from app.api.workspace import router as workspace_router
from app.core.config import settings
from app.core.redis import close_redis_client


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    yield
    await close_redis_client()


def create_app() -> FastAPI:
    application = FastAPI(
        title="DeepSeek Chat Web API",
        version="0.1.0",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/api/health", tags=["health"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok"}

    application.include_router(auth_router, prefix="/api")
    application.include_router(sessions_router, prefix="/api")
    application.include_router(messages_router, prefix="/api")
    application.include_router(files_router, prefix="/api")
    application.include_router(export_router, prefix="/api")
    application.include_router(workspace_router, prefix="/api")

    return application


app = create_app()
