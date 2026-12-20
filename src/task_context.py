"""Per-call filesystem configuration and caches for the shared engine."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache, wraps
import os
from pathlib import Path
import tempfile


@dataclass(frozen=True)
class TaskConfig:
    work_dir: str | None = None
    font_dirs: tuple[str, ...] | None = None


@dataclass
class _Scope:
    config: TaskConfig
    cache: dict = field(default_factory=dict)


_current = ContextVar("engine_task", default=None)


@contextmanager
def task_scope(config: TaskConfig):
    token = _current.set(_Scope(config))
    try:
        yield
    finally:
        _current.reset(token)


def work_root() -> Path:
    scope = _current.get()
    folder = scope.config.work_dir if scope else None
    return Path(folder or os.environ.get("KINDLE_EPUB_FIXER_TEMP_DIR") or tempfile.gettempdir())


def font_directories() -> tuple[str, ...]:
    scope = _current.get()
    if scope and scope.config.font_dirs is not None:
        return scope.config.font_dirs
    return tuple(os.environ.get("KINDLE_EPUB_FIXER_FONT_DIRS", "").split(os.pathsep))


def font_cache(loader):
    default = lru_cache(maxsize=1)(loader)

    @wraps(loader)
    def load():
        scope = _current.get()
        if scope is None:
            return default()
        if loader not in scope.cache:
            scope.cache[loader] = loader()
        return scope.cache[loader]

    def clear():
        scope = _current.get()
        if scope is not None:
            scope.cache.pop(loader, None)
        else:
            default.cache_clear()

    load.cache_clear = clear
    return load
