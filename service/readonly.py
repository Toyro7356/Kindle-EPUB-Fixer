"""Anonymous, operator-allowlisted ESJZone GET requests."""

from email.utils import parsedate_to_datetime
import re
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit

from src.novel_source import NovelReadOptions
from src.source_registry import create_novel_source
from src.source_service import export_request
from src.sources.esjzone.client import ESJZONE_BASE_URL, HOSTS
from src.sources.transport import NetworkPolicy, https_host


class PublicReads:
    def __init__(self, opener, hosts):
        self.opener = opener
        self.hosts = frozenset(hosts)
        self.lock = threading.Lock()
        self.resume_at = 0
        self.expired = False

    @staticmethod
    def delay(headers):
        value = headers.get("Retry-After") if headers else None
        if value and re.fullmatch("[0-9]{1,9}", value):
            return max(1, int(value))
        if value:
            try:
                return max(1, parsedate_to_datetime(value).timestamp() - time.time())
            except (TypeError, ValueError, OverflowError):
                pass
        return 10

    def open(self, request, timeout):
        host = https_host(request.full_url)
        if (request.get_method() != "GET" or request.data is not None or host not in self.hosts
                or request.has_header("Cookie") or request.has_header("Authorization")):
            raise ValueError("仅允许匿名只读请求")
        if getattr(request, "document_hosts", None) is not None:
            parts = urlsplit(request.full_url)
            if host not in HOSTS or not re.fullmatch(r"/(?:detail/\d+|forum/\d+/\d+)\.html", parts.path):
                raise ValueError("不支持的书源页面")
        else:
            request.document_hosts = self.hosts
        with self.lock:
            if self.expired:
                raise ValueError("原站需要授权")
            wait = self.resume_at - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                return self.opener.open(request, timeout=timeout)
            except HTTPError as error:
                try:
                    if error.code == 429:
                        self.resume_at = time.monotonic() + self.delay(error.headers)
                    if error.code in (401, 403):
                        self.expired = True
                    raise RuntimeError(f"读取失败 HTTP {error.code}") from None
                finally:
                    error.close()


class PublicPolicy(NetworkPolicy):
    def opener(self, hosts):
        return PublicReads(super().opener(hosts), hosts)


def public_request(book_id, target, *, policy=None):
    if not re.fullmatch("[0-9]{1,18}", book_id):
        raise ValueError("无效的书籍编号")
    source = create_novel_source("esjzone", network=policy or PublicPolicy(download_limit=16 * 1024**2),
                                 log=lambda message: None)
    options = NovelReadOptions(chapter_workers=1, slow_chapter_workers=1)
    return export_request(source, f"{ESJZONE_BASE_URL}/detail/{book_id}.html", options, output=str(target))
