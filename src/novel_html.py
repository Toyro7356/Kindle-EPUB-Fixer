"""Feed decoded novel text to libxml2 as UTF-8 on all platforms."""

from lxml import html


def document(text: str) -> html.HtmlElement:
    return html.fromstring(text.encode("utf-8"), parser=html.HTMLParser(encoding="utf-8", no_network=True))


def fragment(text: str) -> html.HtmlElement:
    return html.fragment_fromstring(
        text.encode("utf-8"), create_parent="div", parser=html.HTMLParser(encoding="utf-8", no_network=True)
    )
