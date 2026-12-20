"""Resource helpers for Masiro chapter content."""

from __future__ import annotations

import lxml.etree as etree

from ..content import decode_data_image, primary_image_source


def image_source(img: etree._Element) -> str:
    value = primary_image_source(img)
    if value:
        return value
    for attr in ("data-srcset", "srcset"):
        candidates = [part.strip() for part in (img.get(attr) or "").split(",") if part.strip()]
        if candidates:
            return candidates[-1].split()[0]
    return ""
