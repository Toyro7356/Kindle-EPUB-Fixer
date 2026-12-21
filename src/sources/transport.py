"""Network boundary shared by web novel readers and their external assets."""

import http.client
import io
import ipaddress
import re
import socket
import threading
import time
from functools import partial
from dataclasses import dataclass
from collections.abc import Callable
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

from ..image_codec import verified_format


MAX_RESPONSE_BYTES = 32 * 1024**2
MAX_DOWNLOAD_BYTES = 512 * 1024**2
VIRTUAL_DNS_RANGE = ipaddress.ip_network("198.18.0.0/15")


def https_host(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or not re.fullmatch(r"[A-Za-z0-9.-]+", host)
            or parts.netloc.lower() not in (host, f"{host}:443")):
        raise ValueError("仅支持标准 HTTPS 地址")
    return host


def _public_connection(address, timeout, source_address, *, virtual_hosts=frozenset(), blocked_address_hint=""):
    # Connect to the exact validated IP. TLS still authenticates the original name.
    host, port = address
    error = None
    for *_, sockaddr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(sockaddr[0])
        proxy_route = port == 443 and host.lower() in virtual_hosts and ip in VIRTUAL_DNS_RANGE
        if (not ip.is_global and not proxy_route) or ip.is_multicast or ip.is_reserved or (
            ip.version == 6 and ip.is_site_local
        ):
            continue
        try:
            return socket.create_connection((str(ip), port), timeout, source_address)
        except OSError as exc:
            error = exc
    if error:
        raise error
    raise ValueError(blocked_address_hint or "禁止访问本机或内部网络地址")


class _PublicHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, connect, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = connect


class _HTTPSHandler(HTTPSHandler):
    def __init__(self, virtual_hosts, blocked_address_hint):
        super().__init__()
        self.connect = partial(_public_connection, virtual_hosts=frozenset(virtual_hosts),
                               blocked_address_hint=blocked_address_hint)

    def https_open(self, req):
        return self.do_open(_PublicHTTPSConnection, req, context=self._context, connect=self.connect)


class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # urllib otherwise buffers the entire redirect body before following it.
        fp.close()
        if req.data is not None:
            raise ValueError("拒绝重定向提交请求")
        host = https_host(newurl)
        allowed = getattr(req, "document_hosts", None)
        if allowed is not None and host not in allowed:
            raise ValueError("拒绝将书籍请求重定向到站外")
        redirect = super().redirect_request(req, fp, code, msg, headers, newurl)
        redirect.document_hosts = allowed
        if host == https_host(req.full_url) and req.has_header("Cookie"):
            redirect.add_unredirected_header("Cookie", req.get_header("Cookie"))
        return redirect


def source_opener(*, virtual_hosts=frozenset(), allow_all_addresses=False, blocked_address_hint=""):
    # Desktop opt-in uses standard TLS and OS resolution for every host, including redirected assets.
    https = HTTPSHandler() if allow_all_addresses else _HTTPSHandler(virtual_hosts, blocked_address_hint)
    return build_opener(ProxyHandler({}), https, _Redirects())


def source_request(url: str, headers: dict, hosts: set[str], cookie: str, data=None, *, document=False) -> Request:
    host = https_host(url)
    if (data is not None or document) and host not in hosts:
        raise ValueError("书籍地址不属于当前书源")
    request = Request(url, data=data, headers=headers)
    if document:
        request.document_hosts = hosts
    if cookie and host in hosts:
        request.add_unredirected_header("Cookie", cookie)
    return request


@dataclass(frozen=True)
class NetworkPolicy:
    virtual_dns: bool = False
    check_active: Callable[[], None] | None = None
    download_limit: int = MAX_DOWNLOAD_BYTES
    allow_all_addresses: bool = False
    blocked_address_hint: str = ""

    def opener(self, hosts):
        return source_opener(
            virtual_hosts=hosts if self.virtual_dns else (),
            allow_all_addresses=self.allow_all_addresses,
            blocked_address_hint=self.blocked_address_hint,
        )


class DownloadBudget:
    """One client per conversion, shared by concurrent chapter workers."""

    def __init__(self, policy: NetworkPolicy = NetworkPolicy()):
        self.remaining = min(MAX_DOWNLOAD_BYTES, policy.download_limit)
        self.lock = threading.Lock()
        self.check_active = policy.check_active

    def fetch(self, opener, request: Request, timeout: float) -> bytes:
        if self.check_active is not None:
            self.check_active()
        with self.lock:
            if self.remaining <= 0:
                raise ValueError("已达到本次下载大小限制")
        with opener.open(request, timeout=timeout) as response:
            return self.read(response)

    def read(self, response) -> bytes:
        deadline = time.monotonic() + 120
        read = getattr(response, "read1", response.read)
        body = io.BytesIO()
        while True:
            if self.check_active is not None:
                self.check_active()
            if time.monotonic() > deadline:
                raise TimeoutError("下载超时")
            with self.lock:
                available = min(self.remaining, MAX_RESPONSE_BYTES - body.tell())
            # One extra byte distinguishes an exact fit from a truncated stream.
            chunk = read(min(64 * 1024, available + 1))
            if not chunk:
                if getattr(response, "length", None):
                    raise http.client.IncompleteRead(body.getvalue(), response.length)
                return body.getvalue()
            with self.lock:
                if len(chunk) > self.remaining:
                    self.remaining = 0
                    raise ValueError("已达到本次下载大小限制")
                self.remaining -= len(chunk)
                if body.tell() + len(chunk) > MAX_RESPONSE_BYTES:
                    raise ValueError("下载内容超过安全大小限制")
            body.write(chunk)


def image_type(data: bytes) -> tuple[str, str]:
    fmt = verified_format(data)
    return (".jpg" if fmt == "jpeg" else f".{fmt}", f"image/{fmt}")
