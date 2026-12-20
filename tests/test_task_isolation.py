import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from src.font_matching import _configured_family_aliases
from src.novel_build import NovelBuildOptions
from src.novel_source import NovelBook, NovelChapter, NovelReadOptions
from src.source_registry import create_novel_source
from src.source_service import confirm
from src.sources.lightnovel import LightNovelPurchasePlan
from src.sources.transport import DownloadBudget, NetworkPolicy
from src.task_context import TaskConfig, work_root
from src.tasks import ConversionRequest, TaskCancelled, run_task


class TaskIsolationTests(unittest.TestCase):
    def test_alternate_directories_settings_results_and_progress(self):
        before = dict(os.environ)
        with tempfile.TemporaryDirectory() as parent:
            for name in ("First", "Other", "First"):
                root = Path(parent) / name
                root.mkdir(exist_ok=True)
                (root / "font-settings.json").write_text(json.dumps({"family_aliases": {"alias": [name]}}))
                cfg = TaskConfig(str(root), (str(root),))
                seen = []

                def read(url, options):
                    seen.append((work_root(), _configured_family_aliases("alias")))
                    return NovelBook(name, "", "", chapters=[NovelChapter(name, "<p>Page</p>")])

                source = Mock(display_name=name, read=read)
                events = []
                result = run_task(ConversionRequest(source, NovelBuildOptions("", output_dir=str(root))),
                                  config=cfg, progress=events.append)
                self.assertEqual(result.status, "success", result)
                self.assertEqual(seen, [(root, (name,))])
                self.assertEqual(Path(result.outputs[0]).parent, root)
                self.assertEqual([event.message for event in events if event.phase == "output"], result.outputs)
                self.assertIn(f"Reading {name} source data", [event.message for event in events])
            self.assertEqual(dict(os.environ), before)

    def test_separate_budget_and_cancel_before_request(self):
        budget = DownloadBudget(NetworkPolicy(download_limit=3))
        other = DownloadBudget(NetworkPolicy(download_limit=3))
        self.assertEqual(budget.read(io.BytesIO(b"abc")), b"abc")
        self.assertEqual(other.remaining, 3)
        with self.assertRaises(ValueError):
            budget.read(io.BytesIO(b"d"))
        check = Mock(side_effect=TaskCancelled)
        source = create_novel_source("esjzone", network=NetworkPolicy(check_active=check))
        with self.assertRaises(TaskCancelled):
            source.reader.client.get_document("/detail/1.html")
        check.assert_called_once()

    def test_requote_needs_exact_amount_and_count(self):
        source = Mock(source_id="lightnovel")
        source.preview_purchase.return_value = LightNovelPurchasePlan(2, 5, 10, True)
        for approval in (None, {"total_cost": 5, "chapter_count": 1}, {"total_cost": 6, "chapter_count": 2}):
            with self.assertRaises(ValueError):
                confirm(source, "offline", NovelReadOptions(), approval)
        source.unlock_resources.assert_not_called()
        source.read.assert_not_called()
