import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from src import backend_cli
from src.novel_source import NovelBook, NovelChapter
from src.sources.lightnovel import LightNovelSource


class BackendEvents(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.book = NovelBook("Offline", "Author", "", chapters=[NovelChapter("One", "<p>Text</p>")])

    def run_cli(self, *args):
        stream = io.StringIO()
        code = 0
        with patch.object(sys, "argv", ["backend", *args, "--output-dir", str(self.root)]), redirect_stdout(stream):
            try:
                backend_cli.main()
            except SystemExit as error:
                code = error.code
        events = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertTrue(all(item["event"] in {"done", "log", "progress", "error"} for item in events))
        return code, events[-1]

    def test_legacy_sources_and_repair(self):
        for source in ("esjzone", "masiro"):
            with patch.object(backend_cli, "create_novel_source") as factory:
                factory.return_value.read.return_value = self.book
                code, reply = self.run_cli("--" + source + "-url", "offline")
                self.assertEqual((code, reply["event"], reply["status"]), (0, "done", "success"))
                self.assertEqual(reply["outputs"], [reply["output"]])
        code, reply = self.run_cli("--input", reply["output"], "--output", str(self.root / "copy.epub"))
        self.assertEqual((code, reply["event"]), (0, "done"))

    @patch("ssl.SSLContext.wrap_socket")
    @patch("src.sources.transport.socket.socket")
    @patch("src.sources.transport.socket.getaddrinfo")
    def test_fake_ip_includes_redirected_external_images_only_when_enabled(self, lookup, sock, wrap):
        args = ("--novel-source", "esjzone", "--novel-url", "https://www.esjzone.cc/detail/7.html",
                "--novel-cookie", "session=example")
        addresses = {"www.esjzone.cc": "198.18.0.42", "p.sda1.dev": "198.18.0.43", "cdn.example": "172.22.0.7"}
        lookup.side_effect = lambda host, port, *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (addresses[host], port))
        ]
        code, reply = self.run_cli(*args)
        self.assertEqual(code, 1)
        self.assertIn("兼容 Fake IP", reply["message"])
        sock.assert_not_called()

        def response(body):
            return io.BytesIO(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + body)

        png = io.BytesIO()
        Image.new("RGB", (12, 16), "blue").save(png, "PNG")
        wrap.return_value.makefile.side_effect = [
            response(b'<div id="chapterList"><a href="/forum/7/1.html">First</a></div>'),
            response('<div class="forum-content"><p>First chapter</p><img src="https://p.sda1.dev/22/插图 1.png"></div>'.encode()),
            io.BytesIO(b"HTTP/1.1 302 Found\r\nLocation: https://cdn.example/image.png\r\nContent-Length: 0\r\n\r\n"),
            response(png.getvalue()),
        ]
        code, reply = self.run_cli(*args, "--allow-fake-ip")
        self.assertEqual((code, reply["status"]), (0, "success"), reply)
        with ZipFile(reply["output"]) as epub:
            self.assertIn(png.getvalue(), [epub.read(path) for path in epub.namelist() if path.endswith(".png")])
        hosts = ["www.esjzone.cc", "www.esjzone.cc", "p.sda1.dev", "cdn.example"]
        self.assertEqual([call.args[0] for call in sock.return_value.connect.call_args_list],
                         [(addresses[host], 443) for host in hosts])
        self.assertEqual([call.kwargs["server_hostname"] for call in wrap.call_args_list], hosts)
        requests = [call.args[0] for call in wrap.return_value.sendall.call_args_list]
        self.assertEqual([b"session=example" in request for request in requests], [True, True, False, False])

        code, reply = self.run_cli(*args)
        self.assertEqual(code, 1)
        self.assertIn("兼容 Fake IP", reply["message"])
        self.assertEqual(sock.return_value.connect.call_count, 4)

    def test_multivolume_incomplete_and_failure(self):
        args = ("--novel-source", "lightnovel", "--novel-url", "offline", "--novel-split-volumes")
        with patch.object(LightNovelSource, "iter_books", return_value=iter((self.book, self.book))):
            code, reply = self.run_cli(*args)
        self.assertEqual((code, len(reply["outputs"])), (0, 2))

        def interrupted(*args, **kwargs):
            yield self.book
            raise RuntimeError("missing volume")

        with patch.object(LightNovelSource, "iter_books", interrupted):
            code, reply = self.run_cli(*args)
            self.assertEqual((code, reply["event"], reply["status"]), (3, "done", "partial"))
            self.assertEqual(reply["errors"], ["missing volume"])
            self.assertTrue(Path(reply["output"]).is_file())
        with patch.object(LightNovelSource, "iter_books", side_effect=RuntimeError("offline")):
            code, reply = self.run_cli(*args)
            self.assertEqual((code, reply["event"], reply["status"]), (1, "error", "failed"))
            self.assertEqual(reply["outputs"], [])

    def test_cooperative_cancellation(self):
        with patch.dict(os.environ, {"KINDLE_EPUB_FIXER_CANCEL_FILE": str(self.root)}):
            code, reply = self.run_cli("--esjzone-url", "offline")
        self.assertEqual((code, reply["event"], reply["status"]), (130, "error", "cancelled"))
        self.assertFalse(list(self.root.iterdir()))

    def test_cancel_between_quote_and_resource_confirmation(self):
        signal = self.root / "stop"
        with patch.dict(os.environ, {"KINDLE_EPUB_FIXER_CANCEL_FILE": str(signal)}), \
                patch.object(backend_cli.source_service, "confirm", side_effect=lambda *args: signal.touch()), \
                patch.object(LightNovelSource, "unlock_resources", side_effect=AssertionError("cancelled")) as unlock:
            code, reply = self.run_cli("--novel-source", "lightnovel", "--novel-url", "offline",
                                       "--novel-auto-purchase", "--novel-approved-chapters", "1",
                                       "--novel-max-purchase-cost", "1", "--lightnovel-resource", "1",
                                       "--lightnovel-unlock-resources")
        unlock.assert_not_called()
        self.assertEqual((code, reply["status"]), (130, "cancelled"))

    def test_cancel_signal_reaches_reader_before_any_network(self):
        signal = self.root / "stop"

        def create(*args, **kwargs):
            signal.touch()
            return original(*args, **kwargs)

        original = backend_cli.create_novel_source
        with patch.dict(os.environ, {"KINDLE_EPUB_FIXER_CANCEL_FILE": str(signal)}), \
                patch.object(backend_cli, "create_novel_source", side_effect=create), \
                patch("src.sources.transport.source_opener") as opener:
            opener.return_value.open.side_effect = AssertionError("cancelled")
            code, reply = self.run_cli("--novel-source", "esjzone", "--novel-search", "demo")
        opener.return_value.open.assert_not_called()
        self.assertEqual((code, reply["status"]), (130, "cancelled"))
