"""LightNovel.fun models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LightNovelVolume:
    id: str
    title: str
    chapter_count: int
    cover_url: str
    description: str = ""
    first_chapter_title: str = ""
    front_matter_detection: str = "unknown"


@dataclass(frozen=True)
class LightNovelResourcePost:
    volume_title: str
    chapter_title: str
    reader_url: str
    access: str
    coin_price: int = 0
    links: tuple[tuple[str, str], ...] = ()
    chapter_id: str = ""


@dataclass(frozen=True)
class LightNovelPurchasePlan:
    chapter_count: int
    total_cost: int
    account_balance: int | None
    logged_in: bool


@dataclass(frozen=True)
class _ChapterRef:
    id: str
    volume_id: str
    title: str
    url: str
    is_volume: bool = False
    is_first_in_volume: bool = False
