import lxml.etree as etree

from .constants import NS_DC, NS_OPF


def language_elements(root: etree._Element) -> list[etree._Element]:
    metadata = root.find(f"{{{NS_OPF}}}metadata")
    if metadata is None:
        return []
    return [child for child in metadata if child.tag in {f"{{{NS_DC}}}language", f"{{{NS_OPF}}}language", "language"}]


def get_declared_languages_from_root(root: etree._Element) -> list[str]:
    return [language for node in language_elements(root) if (language := (node.text or "").strip().lower())]


def get_book_language_from_root(root: etree._Element) -> str:
    languages = get_declared_languages_from_root(root)
    return languages[0] if languages else ""


def get_book_language(opf_path: str) -> str:
    tree = etree.parse(opf_path)
    return get_book_language_from_root(tree.getroot())


def get_effective_book_language(opf_path: str, root: etree._Element | None = None) -> str:
    from .language_fix import detect_language_from_book

    root = root if root is not None else etree.parse(opf_path).getroot()
    languages = get_declared_languages_from_root(root)
    return languages[0] if languages else (detect_language_from_book(opf_path) or "").lower()
