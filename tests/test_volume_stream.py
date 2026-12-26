import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from src.novel_build import NovelBuildOptions, build_novel_epubs
from src.novel_epub import KindleNovelEpubConverter
from src.sources.lightnovel import LightNovelClient, LightNovelSource


class VolumeStreamTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.client = Mock(spec=LightNovelClient)
        self.source = LightNovelSource(self.client, lambda _: None, auto_purchase=True, max_purchase_cost=0)
        self.options = NovelBuildOptions("https://www.lightnovel.fun/cn/book/1", output_dir=directory.name,
                                         split_volumes=True, chapter_retries=0)
        self.client.catalog.side_effect = self.catalog
        self.client.read_api.side_effect = self.read
        self.source._purchase = Mock()

    def catalog(self, operation, **kwargs):
        if operation == "get-book-volumes":
            return [{"volume_id": index, "title": f"卷{index}", "chapter_count": 1} for index in (1, 2, 3)]
        return [{"chapter_id": kwargs["volume_id"], "title": "章节"}]

    def read(self, operation, **kwargs):
        if operation == "get-book-detail":
            return {"title": "离线书", "author_name": "测试"}
        return {"unlocked": 1, "body_snapshot": {"body_html": "<p>正文</p>"}}

    def assert_only_first_volume(self):
        first, = list(self.root.iterdir())
        with ZipFile(first) as archive:
            self.assertIn("<dc:title>离线书 01</dc:title>", archive.read("OEBPS/content.opf").decode())
            self.assertIsNone(archive.testzip())
        self.source._purchase.assert_called_once()
        self.assertEqual(len(self.source._purchase.call_args.args[1]), 3)

    def test_missing_chapter_does_not_remove_complete_volume(self):
        def missing(operation, **kwargs):
            if kwargs.get("chapter_id") == "2":
                raise RuntimeError("Offline missing chapter")
            return self.read(operation, **kwargs)

        self.client.read_api.side_effect = missing
        with self.assertRaisesRegex(RuntimeError, "No chapters"):
            build_novel_epubs(self.source, self.options)
        self.assert_only_first_volume()

    def test_disk_error_does_not_publish_partial_volume(self):
        self.interrupt_second(OSError)

    def test_cancel_does_not_publish_partial_volume(self):
        self.interrupt_second(KeyboardInterrupt)

    def interrupt_second(self, failure):
        original = KindleNovelEpubConverter._zip_epub
        calls = []

        def interrupt(converter, root, stream):
            calls.append(root)
            if len(calls) == 2:
                stream.write(b"partial")
                raise failure()
            original(converter, root, stream)

        with patch.object(KindleNovelEpubConverter, "_zip_epub", interrupt), self.assertRaises(failure):
            build_novel_epubs(self.source, self.options)
        self.assert_only_first_volume()
        self.assertTrue(all(not path.exists() for path in calls))
