from concurrent.futures import ThreadPoolExecutor
from http.client import IncompleteRead
from io import BytesIO
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from PIL import Image

from src import epub_io, process_epub
from src.constants import NS_CONTAINER, NS_OPF
from src.novel_build import NovelBuildOptions, build_novel_epubs
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
from src.novel_source import NovelBook, NovelChapter
from src.sources import transport
from src.sources.esjzone.client import EsjzoneClient
from src.sources.lightnovel import LightNovelClient
from src.sources.masiro.client import MasiroClient


class BookSecurityTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.input = self.folder / "book.epub"
        self.output = self.folder / "repaired.epub"

    def make_book(self, package="OPS/book.opf", href="../Text/p.xhtml", default=False):
        dtd = f'<!DOCTYPE package [<!ATTLIST item href CDATA "{href}">]>' if default else ""
        attr = "" if default else f'href="{href}"'
        with ZipFile(self.input, "w") as z:
            z.writestr("mimetype", "application/epub+zip")
            z.writestr("META-INF/container.xml", f'<container xmlns="{NS_CONTAINER}">'
                       f'<rootfiles><rootfile full-path="{package}"/></rootfiles></container>')
            z.writestr("OPS/book.opf", f'{dtd}<package xmlns="{NS_OPF}"><metadata/><manifest>'
                       f'<item id="p" media-type="application/xhtml+xml" {attr}/></manifest>'
                       '<spine><itemref idref="p"/></spine></package>')
            z.writestr("Text/p.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><body>Book</body></html>')

    def repair(self):
        process_epub(str(self.input), str(self.output), log=lambda _: None)

    def test_internal_parent_link_is_repaired(self):
        self.make_book()
        self.repair()
        with ZipFile(self.output) as z:
            self.assertIn(b"<?xml", z.read("Text/p.xhtml"))

    def test_paths_checked_before_repair(self):
        marker = self.folder / "untouched.txt"
        marker.write_bytes(b"unchanged")
        for bad in ("../../other", r"..\..\other", "/absolute", "//host/share", "D:other",
                    "%2e%2e/%2e%2e/other", "file:///other", str(marker), "CON.txt"):
            for options in (dict(package=bad), dict(href=bad), dict(href=bad, default=True)):
                with self.subTest(options=options):
                    self.make_book(**options)
                    with self.assertRaises(ValueError):
                        self.repair()
                    self.assertFalse(self.output.exists())
                    self.assertEqual(marker.read_bytes(), b"unchanged")

    def test_expansion_limits_and_cleanup(self):
        with ZipFile(self.input, "w") as z:
            z.writestr("a", b"123")
            z.writestr("b", b"456")
        for limits in (dict(MAX_ENTRY_BYTES=2), dict(MAX_BOOK_BYTES=5), dict(MAX_ENTRIES=1)):
            with patch.multiple(epub_io, **limits), self.assertRaises(ValueError):
                self.repair()
        with patch.object(epub_io, "MAX_BOOK_BYTES", 6):
            self.repair()
        with ZipFile(self.output) as z:
            self.assertEqual(z.read("b"), b"456")

    def test_long_unicode_titles_keep_their_collision_suffix(self):
        book = NovelBook("夏日来信🌙" * 30, "author", "", chapters=[NovelChapter("First", "<p>Test</p>")])
        converter = KindleNovelEpubConverter(lambda _: None)
        options = EpubConversionOptions(output_dir=str(self.folder), validate_output=False)
        first = converter.convert(book, options)
        second = converter.convert(book, options)
        self.assertTrue(second.endswith(" (2).epub"))
        for path in (first, second):
            with ZipFile(path) as archive:
                self.assertIsNone(archive.testzip())

    def test_generated_titles_never_replace_an_existing_file(self):
        book = NovelBook("A" * 130, "author", "", chapters=[NovelChapter("First", "<p>Test</p>")])
        existing = self.folder / ("A" * 120 + ".epub")
        existing.write_bytes(b"first")
        source = Mock()
        source.read_books.return_value = [book, book]
        paths = build_novel_epubs(source, NovelBuildOptions(
            "", output_dir=str(self.folder), split_volumes=True, validate_output=False,
        ), log=lambda _: None)
        options = EpubConversionOptions(output_path=str(self.folder), validate_output=False)
        paths.append(KindleNovelEpubConverter(lambda _: None).convert(book, options))
        self.assertEqual(len(set(paths)), 3)
        self.assertEqual(existing.read_bytes(), b"first")
        for path in paths:
            with ZipFile(path) as z:
                self.assertIsNone(z.testzip())


class SourceSecurityTests(unittest.TestCase):
    def test_cookie_scope_and_resource_schemes(self):
        for cls in (EsjzoneClient, MasiroClient, LightNovelClient):
            client = cls(cookie="session=example")
            client.throttle_seconds = 0
            client._opener = Mock()
            client._opener.open.side_effect = lambda *a, **kw: BytesIO(b"ok")
            get = client.request if cls is LightNovelClient else client.get_bytes
            site = getattr(client, "base_url", "https://www.lightnovel.fun")
            get(site + "/book")
            self.assertEqual(client._opener.open.call_args.args[0].get_header("Cookie"), "session=example")
            get(site + ".example.org/image")
            self.assertIsNone(client._opener.open.call_args.args[0].get_header("Cookie"))
            for url in (site + ":8080/", site.replace("https:", "http:"), "file:///image",
                        "https://user@example.org/", "ftp://example.org/a"):
                with self.assertRaises(ValueError):
                    get(url)
            self.assertEqual(client._opener.open.call_count, 2)

    def test_redirects_preserve_only_authorized_requests(self):
        def follow(req, url):
            return transport._Redirects().redirect_request(req, BytesIO(), 302, "", {}, url)

        args = ("https://site.example/a", {}, {"site.example"}, "session=test")
        asset = transport.source_request(*args)
        self.assertIsNone(follow(asset, "https://cdn.example/b").get_header("Cookie"))
        doc = transport.source_request(*args, document=True)
        same = follow(doc, "https://site.example/b")
        self.assertEqual(same.get_header("Cookie"), "session=test")
        for req, url in [(same, "https://elsewhere.example/"), (asset, "http://site.example/"),
                         (transport.source_request(*args, data=b"post"), "https://site.example/b")]:
            with self.assertRaises(ValueError):
                follow(req, url)

    @patch("src.sources.transport.socket.create_connection")
    @patch("src.sources.transport.socket.getaddrinfo")
    def test_only_public_resolved_addresses_are_used(self, lookup, connect):
        for ip in ("127.0.0.1", "10.1.1.1", "169.254.1.1", "::1", "fec0::1", "fd00::1"):
            lookup.return_value = [(None, None, None, "", (ip, 443))]
            with self.assertRaises(ValueError):
                transport._public_connection(("cdn.example", 443), 5, None)
        connect.assert_not_called()
        lookup.return_value = [(None, None, None, "", ("1.1.1.1", 443))]
        transport._public_connection(("cdn.example", 443), 5, None)
        connect.assert_called_once_with(("1.1.1.1", 443), 5, None)

    @patch("src.sources.transport.socket.create_connection")
    @patch("src.sources.transport.socket.getaddrinfo")
    def test_restricted_network_policies_and_public_fallback(self, lookup, connect):
        def answers(*addresses):
            lookup.return_value = [(None, None, None, "", (ip, 443)) for ip in addresses]

        policy = transport.NetworkPolicy(virtual_dns=True)
        client = EsjzoneClient(network=policy, throttle_seconds=0)
        for ip in ("127.0.0.1", "10.0.0.1", "192.168.0.2", "169.254.169.254", "::1", "fd00::1"):
            answers(ip)
            with self.subTest(ip=ip), self.assertRaisesRegex(ValueError, "禁止访问本机"):
                client.get_bytes("/detail/1.html")
        answers("198.19.255.254")
        for host in ("198.19.255.254", "www.esjzone.cc.example", "masiro.me", "cdn.example"):
            with self.subTest(host=host), self.assertRaisesRegex(ValueError, "禁止访问本机"):
                client.get_bytes(f"https://{host}/cover.jpg")
        disabled = EsjzoneClient(network=transport.NetworkPolicy(blocked_address_hint="enable Fake IP"), throttle_seconds=0)
        with self.assertRaisesRegex(ValueError, "enable Fake IP"):
            disabled.get_bytes("https://cdn.example/cover.jpg")
        connect.assert_not_called()

        connect.side_effect = ValueError("reached socket")
        with self.assertRaisesRegex(ValueError, "reached socket"):
            client.get_bytes("https://I.MEEE.COM.TW/cover.jpg")
        self.assertEqual(connect.call_args.args[0], ("198.19.255.254", 443))
        answers("198.18.0.12", "1.1.1.1")
        with self.assertRaisesRegex(ValueError, "reached socket"):
            disabled.get_bytes("/")
        self.assertEqual(connect.call_args.args[0], ("1.1.1.1", 443))

    @patch("socket.socket")
    @patch("socket.getaddrinfo")
    def test_desktop_opt_in_accepts_any_resolved_address_for_all_sources(self, lookup, sock):
        policy = transport.NetworkPolicy(allow_all_addresses=True)
        sock.return_value.connect.side_effect = ValueError("reached socket")
        for cls in (EsjzoneClient, MasiroClient, LightNovelClient):
            client = cls(network=policy)
            client.throttle_seconds = 0
            get = client.request if cls is LightNovelClient else client.get_bytes
            for ip in ("198.18.1.2", "100.64.0.1", "10.2.3.4", "127.0.0.1", "fd00::7", "::1"):
                with self.subTest(client=cls.__name__, ip=ip):
                    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
                    address = (ip, 443, 0, 0) if ":" in ip else (ip, 443)
                    lookup.return_value = [(family, socket.SOCK_STREAM, 6, "", address)]
                    with self.assertRaisesRegex(ValueError, "reached socket"):
                        get("https://external.example/image.png")
                    sock.return_value.connect.assert_called_with(address)
            with self.assertRaisesRegex(ValueError, "HTTPS"):
                get("http://external.example/image.png")

    def test_invalid_images_and_truncated_bodies(self):
        with self.assertRaises(OSError):
            transport.image_type(b"plain text")
        stream = BytesIO()
        Image.new("RGB", (2, 2)).save(stream, "PNG")
        self.assertEqual(transport.image_type(stream.getvalue()), (".png", "image/png"))
        truncated = BytesIO(b"abc")
        truncated.length = 2
        with self.assertRaises(IncompleteRead):
            transport.DownloadBudget().read(truncated)

    def test_download_limits(self):
        budget = transport.DownloadBudget()
        with patch.object(transport, "MAX_RESPONSE_BYTES", 3):
            self.assertEqual(budget.read(BytesIO(b"abc")), b"abc")
            with self.assertRaises(ValueError):
                budget.read(BytesIO(b"abcd"))
        budget.remaining = 3
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(budget.read, BytesIO(b"ab")) for _ in range(2)]
        self.assertEqual(sum(isinstance(job.exception(), ValueError) for job in jobs), 1)
        opener = Mock()
        with self.assertRaises(ValueError):
            budget.fetch(opener, Mock(), 5)
        opener.open.assert_not_called()

    def test_payment_transport_error_requires_verification(self):
        client = MasiroClient(throttle_seconds=0)
        client._opener = Mock()
        client._opener.open.side_effect = ValueError("redirect refused")
        with self.assertRaisesRegex(RuntimeError, "purchase result is unknown"):
            client.post_form_json("/admin/pay", {}, csrf_token="example")
        client._opener.open.assert_called_once()
