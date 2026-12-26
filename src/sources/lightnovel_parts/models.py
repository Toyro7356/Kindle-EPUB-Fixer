"""LightNovel.fun models."""

from __future__ import annotations

from dataclasses import dataclass

from ...novel_catalog import CatalogChapter, NovelVolume as LightNovelVolume, catalog_volume_names, volume_labels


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


class _ChapterRef(CatalogChapter):
    def __init__(self, id: str, volume_id: str, title: str, url: str, is_volume: bool = False,
                 is_first_in_volume: bool = False):
        super().__init__(title, url, id=id, volume_id=volume_id, parent_id=volume_id,
                         is_volume=is_volume, is_first_in_volume=is_first_in_volume)
