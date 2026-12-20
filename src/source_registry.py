"""Registry for website novel source adapters."""

from __future__ import annotations

from .sources.esjzone import EsjzoneClient, EsjzoneSource
from .sources.lightnovel import LightNovelClient, LightNovelSource
from .sources.masiro import MasiroClient, MasiroSource
from .sources.transport import NetworkPolicy
from .utils import LogCallback, _default_log


def create_novel_source(
    source_id: str,
    *,
    cookie: str = "",
    user_agent: str = "",
    auto_purchase: bool = False,
    max_purchase_cost: int | None = None,
    log: LogCallback = _default_log,
    network: NetworkPolicy = NetworkPolicy(),
    approved_count: int | None = None,
):
    normalized = source_id.strip().lower()
    if normalized == EsjzoneSource.source_id:
        return EsjzoneSource(EsjzoneClient(cookie=cookie, network=network), log)
    if normalized == LightNovelSource.source_id:
        return LightNovelSource(LightNovelClient(cookie=cookie, user_agent=user_agent, network=network), log,
                                auto_purchase=auto_purchase, max_purchase_cost=max_purchase_cost, approved_count=approved_count)
    if normalized == MasiroSource.source_id:
        return MasiroSource(
            MasiroClient(
                network=network,
                cookie=cookie,
                user_agent=user_agent,
                rate_limit_callback=lambda seconds: log(
                    f"[Rate Limit] Masiro cooling down for {seconds:g} second(s)"
                ),
            ),
            log,
            auto_purchase=auto_purchase,
            max_purchase_cost=max_purchase_cost,
            approved_count=approved_count,
        )
    raise ValueError(f"Unsupported novel source: {source_id}")


def available_novel_sources() -> tuple[str, ...]:
    return (EsjzoneSource.source_id, MasiroSource.source_id, LightNovelSource.source_id)
