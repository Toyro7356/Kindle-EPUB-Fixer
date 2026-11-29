"""Compatibility facade for the ESJZone web novel source.

The implementation lives under ``src.sources.esjzone`` so future websites can
share the same source-adapter layout without changing existing imports.
"""

from __future__ import annotations

from .sources.esjzone.source import (
    ESJZONE_BASE_URL,
    EsjzoneBookInfo,
    EsjzoneBuildOptions,
    EsjzoneChapterRef,
    EsjzoneClient,
    EsjzoneReader,
    EsjzoneSearchResult,
    EsjzoneSource,
    build_esjzone_epub,
    search_esjzone,
)

__all__ = [
    "ESJZONE_BASE_URL",
    "EsjzoneBookInfo",
    "EsjzoneBuildOptions",
    "EsjzoneChapterRef",
    "EsjzoneClient",
    "EsjzoneReader",
    "EsjzoneSearchResult",
    "EsjzoneSource",
    "build_esjzone_epub",
    "search_esjzone",
]
