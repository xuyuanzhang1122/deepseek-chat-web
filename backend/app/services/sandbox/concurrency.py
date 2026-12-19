"""Limit concurrent sandbox executions on a small VPS."""
from __future__ import annotations

import asyncio

from app.core.config import get_settings

_semaphore: asyncio.Semaphore | None = None


def get_sandbox_semaphore() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(max(1, int(get_settings().SANDBOX_MAX_CONCURRENT)))
    return _semaphore


def reset_sandbox_semaphore_for_tests() -> None:
    global _semaphore
    _semaphore = None
