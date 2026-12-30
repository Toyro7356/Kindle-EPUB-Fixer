import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from src.epub_validator import ValidationIssue
from src.novel_build import NovelBuildOptions
from src.novel_source import NovelBook, NovelChapter
from src.task_context import TaskConfig
from src.tasks import ConversionRequest, RepairRequest, run_task


class OfflineSource:
    display_name = "Offline"

    def __init__(self, count=1, missing=(), fail_after=None):
        self.count = count
        self.missing = missing
        self.fail_after = fail_after

    def iter_books(self, url, options, split):
        for number in range(self.count):
            if number == self.fail_after:
                raise RuntimeError("offline failure")
            yield NovelBook(f"Volume {number}", "Author", "", missing_chapters=self.missing,
                            chapters=[NovelChapter("Opening", "<p>Reading</p>")])

    def read(self, url, options):
        return next(self.iter_books(url, options, False))


class TaskTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.options = NovelBuildOptions("", output_dir=folder.name, split_volumes=True)

    def test_conversion_and_repair(self):
        events = []
        result = run_task(ConversionRequest(OfflineSource(2), self.options), progress=events.append)
        self.assertEqual(result.status, "success")
        self.assertEqual(len(result.outputs), 2)
        self.assertTrue(any(event.phase == "output" for event in events))
        target = self.root / "repaired.epub"
        repair = run_task(RepairRequest(result.outputs[0], str(target)))
        self.assertEqual(repair.status, "success")
        self.assertEqual(repair.outputs, [str(target.resolve())])
        self.assertTrue(target.exists())

    def test_partial_keeps_outputs_and_chapter_names(self):
        result = run_task(ConversionRequest(OfflineSource(2, ("Missing",), 1), self.options))
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.missing_chapters, ["Missing"])
        self.assertEqual(result.errors, ["offline failure"])
        self.assertEqual(len(result.outputs), 1)

    def test_long_publisher_filename_in_nested_work_directory(self):
        original = run_task(ConversionRequest(OfflineSource(), self.options)).outputs[0]
        work = self.root / ("w" * max(1, 88 - len(str(self.root))))
        # Keep folder + relative entry at ~225 characters even when CI nests TEMP.
        # The former 50-character extraction directory took that over MAX_PATH.
        asset = "images/" + "i" * max(1, 214 - len(str(work))) + ".png"
        with ZipFile(original, "a") as book:
            book.writestr(asset, b"asset")
        result = run_task(RepairRequest(original, str(self.root / "copy.epub")),
                          config=TaskConfig(work_dir=str(work)))
        self.assertEqual(result.status, "success", result.errors)
        with ZipFile(result.outputs[0]) as book:
            self.assertEqual(book.read(asset), b"asset")
        self.assertFalse(list(work.iterdir()))

    def test_validation_failure_cannot_report_success(self):
        request = ConversionRequest(OfflineSource(), self.options)
        with patch("src.novel_epub.validate_epub", return_value=[ValidationIssue("Missing font", "missing")]):
            result = run_task(request)
        self.assertEqual(result.status, "partial")
        self.assertIn("Missing font", result.errors)
        with patch("src.core.validate_epub", side_effect=ValueError("invalid markup")):
            repair = run_task(RepairRequest(result.outputs[0], str(self.root / "bad.epub")))
        self.assertEqual(repair.status, "partial")
        self.assertIn("invalid markup", str(repair.errors))

    def test_warning_is_not_a_missing_resource(self):
        with patch("src.novel_epub.validate_epub", return_value=[ValidationIssue("Script", "compatibility", "warning")]):
            result = run_task(ConversionRequest(OfflineSource(), self.options))
        self.assertEqual(result.status, "success")
        self.assertEqual(result.warnings, ["Script"])

    def test_no_outputs_failure_and_preflight_cancel(self):
        failed = run_task(ConversionRequest(OfflineSource(1, (), 0), self.options))
        self.assertEqual(failed.status, "failed")
        self.assertFalse(failed.outputs)
        cancelled = run_task(ConversionRequest(OfflineSource(), self.options), stopped=lambda: True)
        self.assertEqual(cancelled.status, "cancelled")
        self.assertFalse(list(self.root.iterdir()))

    def test_midway_cancellation_preserves_only_finished_files(self):
        events = []
        result = run_task(ConversionRequest(OfflineSource(3), self.options),
                          progress=events.append, stopped=lambda: any(event.phase == "output" for event in events))
        self.assertEqual(result.status, "cancelled")
        self.assertEqual(len(result.outputs), 1)
        self.assertEqual(list(self.root.iterdir()), [Path(result.outputs[0])])
