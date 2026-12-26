"""LightNovel.fun purchase."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from ...novel_catalog import NovelCatalog
from ...novel_source import NovelReadOptions
from .models import (
    LightNovelVolume,
    LightNovelPurchasePlan,
    _ChapterRef,
)
from .parsing import (
    _book_address,
    _is_locked,
    _access_requirement,
    _is_epub_resource,
    _coin_price,
)


class LightNovelPurchases:
    def _purchase_targets(self, book_id: str, refs: list[_ChapterRef]) -> list[tuple[_ChapterRef, int]]:
        refs = list({chapter.id: chapter for chapter in refs}.values())

        def inspect(chapter: _ChapterRef):
            data = self._chapter_details(book_id, chapter, timeout=20)
            if not _is_locked(data):
                return None
            requirement = _access_requirement(data)
            if requirement != "coin":
                raise RuntimeError(f"「{chapter.title}」需要其他阅读权限，请在原站确认。")
            price = _coin_price(data)
            if price == 0:
                raise RuntimeError(f"「{chapter.title}」没有返回可确认的轻币价格。")
            return chapter, price

        with ThreadPoolExecutor(max_workers=4) as pool:
            return [target for target in pool.map(inspect, refs) if target is not None]

    def _session_plan(self, targets: list[tuple[_ChapterRef, int]]) -> LightNovelPurchasePlan:
        data = self.client.session()
        logged_in = data.get("logged_in") in (1, "1", True)
        user = data.get("user") or {}
        balance = user.get("balance")
        fields = [user, balance] if isinstance(balance, dict) else [user]
        amount = next((field[name] for field in fields for name in ("coin", "light_coin", "lightCoin")
                       if field.get(name) is not None), None)
        return LightNovelPurchasePlan(
            len(targets), sum(price for _, price in targets),
            int(amount) if amount is not None else None, logged_in,
        )

    def _resource_refs(self, book_id: str, url: str, volumes: list[LightNovelVolume],
                       chapter_ids: tuple[str, ...]) -> list[_ChapterRef]:
        if not chapter_ids:
            raise ValueError("请先选择要解锁的 EPUB 资源。")
        refs = [chapter for volume in volumes for chapter, _ in self._volume_chapters(book_id, url, volume.id)
                if chapter.id in chapter_ids]
        if set(chapter_ids) != {chapter.id for chapter in refs}:
            raise ValueError("所选资源已变化，请重新读取目录。")
        return refs

    def preview_purchase(self, book_url: str, options: NovelReadOptions,
                         *, split: bool = False, resource_ids: tuple[str, ...] = ()) -> LightNovelPurchasePlan:
        book_id, url = _book_address(book_url)
        self.client.check_configured_session()
        volumes = self.list_volumes(url)
        if resource_ids:
            if not _is_epub_resource(self._book_details(book_id, url)):
                raise ValueError("当前作品不属于 EPUB 资源帖。")
            refs = self._resource_refs(book_id, url, volumes, resource_ids)
        else:
            parts = self._plan(book_id, url, NovelCatalog("", volumes), options, split)
            refs = [ref for part in parts for ref in part.chapters]
        return self._session_plan(self._purchase_targets(book_id, refs))

    def _purchase(self, book_id: str, refs: list[_ChapterRef]) -> None:
        if not self.auto_purchase or self.max_purchase_cost is None or self.max_purchase_cost < 0:
            raise RuntimeError("请先确认本次解锁金额。")
        targets = self._purchase_targets(book_id, refs)
        plan = self._session_plan(targets)
        if self.approved_count is not None and (plan.total_cost != self.max_purchase_cost or plan.chapter_count != self.approved_count):
            raise RuntimeError("报价已变化，请重新确认费用")
        if not targets:
            return
        if not plan.logged_in:
            raise RuntimeError("请先登录轻之国度再解锁。")
        if plan.total_cost > self.max_purchase_cost:
            raise RuntimeError("轻币价格已变化，请重新确认解锁金额。")
        if plan.account_balance is not None and plan.total_cost > plan.account_balance:
            raise RuntimeError("轻币余额不足，请在原站确认余额。")
        spent = 0
        for chapter, quoted_price in targets:
            current = self._chapter_details(book_id, chapter, timeout=20)
            if not _is_locked(current):
                continue
            price = _coin_price(current)
            if _access_requirement(current) != "coin" or price != quoted_price or spent + price > self.max_purchase_cost:
                raise RuntimeError("章节权限或价格已变化，请重新确认解锁金额。")
            try:
                self.client.unlock_chapter(chapter)
            except Exception as error:
                raise RuntimeError(f"「{chapter.title}」解锁请求未确认。请刷新目录检查结果后重试。") from error
            unlocked = self._chapter_details(book_id, chapter, timeout=20)
            if _is_locked(unlocked):
                raise RuntimeError(f"「{chapter.title}」解锁结果未确认，请刷新目录后检查。")
            spent += price
            self.log(f"已解锁「{chapter.title}」（{price} 轻币）")

    def unlock_resources(self, book_url: str, chapter_ids: tuple[str, ...]):
        book_id, url = _book_address(book_url)
        self.client.check_configured_session()
        if not _is_epub_resource(self._book_details(book_id, url)):
            raise ValueError("当前作品不属于 EPUB 资源帖。")
        volumes = self.list_volumes(url)
        refs = self._resource_refs(book_id, url, volumes, chapter_ids)
        self._purchase(book_id, refs)
        return self.inspect_catalog(url)
