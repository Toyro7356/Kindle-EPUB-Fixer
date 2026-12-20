"""LightNovel.fun client."""

from __future__ import annotations

import json
import re
from urllib.error import HTTPError
from urllib.parse import unquote

from ..transport import DownloadBudget, NetworkPolicy, source_request
from .models import _ChapterRef


BASE_URL = "https://www.lightnovel.fun"
HOSTS = {"www.lightnovel.fun", "lightnovel.fun"}
AUTH_COOKIES = ("lk_security_key", "security_key", "lkSecurityKey", "pc_security_key")
PAGE_SIZE = 50


class LightNovelClient:
    def __init__(self, cookie: str = "", user_agent: str = "", *, network: NetworkPolicy = NetworkPolicy()) -> None:
        cookie = re.sub(r"[\r\n\t\ufeff\u200b]", "", cookie).strip().removeprefix("Cookie:")
        self.cookie = "; ".join(part.strip() for part in cookie.split(";") if "=" in part)
        cookies = dict(part.split("=", 1) for part in self.cookie.split("; ") if part)
        self.security_key = next((unquote(cookies[name]) for name in AUTH_COOKIES if cookies.get(name)), "")
        self.user_agent = user_agent or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/138.0 Safari/537.36"
        self._opener = network.opener(HOSTS)
        self._budget = DownloadBudget(network)

    def request(self, url: str, *, referer: str = "", timeout: float = 20, payload: dict | None = None) -> bytes:
        headers = {"User-Agent": self.user_agent, "Accept-Language": "zh-CN,zh;q=0.9"}
        if referer:
            headers["Referer"] = referer
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers.update({"Content-Type": "application/json", "Accept": "application/json", "Origin": BASE_URL})
        request = source_request(url, headers, HOSTS, self.cookie, body)
        try:
            return self._budget.fetch(self._opener, request, timeout)
        except HTTPError as exc:
            with exc:
                if exc.code in (401, 403):
                    raise RuntimeError(f"请求被拒绝（HTTP {exc.code}），请检查访问权限或刷新轻之国度登录。") from exc
                raise RuntimeError(f"轻之国度请求失败（HTTP {exc.code}）。") from exc

    def _post_api(self, route: str, *, referer: str, timeout: float, payload: dict, require_data: bool = True):
        url = f"{BASE_URL}/api/pc-proxy/api/{route}"
        response = json.loads(self.request(url, referer=referer, timeout=timeout, payload=payload))
        if response.get("code") != 0 or (require_data and not isinstance(response.get("data"), dict)):
            raise RuntimeError(f"轻之国度接口 {route.rsplit('/', 1)[-1]} 返回错误（{response.get('code', '未知')}）。")
        return response.get("data")

    def session(self) -> dict:
        if not self.security_key:
            return {}
        return self._post_api(
            "bff/auth-session-v1", referer=BASE_URL + "/", timeout=12,
            payload={"security_key": self.security_key},
        )

    def verify_session(self) -> bool:
        data = self.session()
        return data.get("logged_in") in (1, "1", True)

    def unlock_chapter(self, chapter: _ChapterRef) -> None:
        if not self.security_key:
            raise RuntimeError("请先登录轻之国度。")
        self._post_api(
            "new-content-read/unlock-chapter", referer=chapter.url, timeout=20,
            payload={"security_key": self.security_key, "chapter_id": chapter.id},
            require_data=False,
        )

    def check_configured_session(self) -> None:
        if self.cookie and not self.verify_session():
            raise RuntimeError("轻之国度登录已失效或 Cookie 缺少会话信息，请在应用内重新登录。")

    def read_api(self, operation: str, *, referer: str, timeout: float = 20, **payload) -> dict:
        if self.security_key:
            payload["security_key"] = self.security_key
        return self._post_api(f"new-content-read/{operation}", referer=referer, timeout=timeout, payload=payload)

    def catalog(self, operation: str, *, referer: str, **payload) -> list[dict]:
        items = []
        page = 1
        while True:
            data = self.read_api(operation, referer=referer, page=page, pageSize=PAGE_SIZE, page_size=PAGE_SIZE, **payload)
            entries = data.get("list")
            if not isinstance(entries, list):
                raise RuntimeError("轻之国度返回了无效的目录。")
            items.extend(entries)
            if page >= data.get("pagination", {}).get("page_count", 1):
                return items
            if not entries:
                raise RuntimeError("轻之国度目录分页缺少条目。")
            page += 1
