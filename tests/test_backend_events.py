import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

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
