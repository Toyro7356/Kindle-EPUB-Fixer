import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

from service.jobs import JobError, Jobs, payload
from service.readonly import PublicPolicy, public_request
from service.worker import convert
from src.tasks import TaskConfig, run_task


DETAIL = b'<div id="chapterList"><a href="/forum/7/1.html">First</a></div>'
CHAPTER = '<div class="forum-content">初夏的阅读室</div>'.encode()


class Replay:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        item = self.replies.pop(0)
        if isinstance(item, int):
            raise HTTPError(request.full_url, item, "restricted", {"Retry-After": "3"}, io.BytesIO())
        if isinstance(item, Exception):
            raise item
        return io.BytesIO(item)


class ReadOnlyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.output = self.root / "staged.epub"

    def run_replay(self, replies, limit=16 * 1024**2):
        replay = Replay(replies)
        with patch("src.sources.transport.source_opener", return_value=replay), patch("time.sleep") as delay:
            request = public_request("7", self.output, policy=PublicPolicy(download_limit=limit))
            result = run_task(request, config=TaskConfig(work_dir=str(self.root), font_dirs=()))
        for item in replay.requests:
            self.assertEqual(item.get_method(), "GET")
            self.assertFalse(item.has_header("Cookie") or item.has_header("Authorization"))
        self.assertFalse(replay.replies)
        return result, replay, delay

    def test_success_and_rate_limit_recovery(self):
        result, replay, delay = self.run_replay([DETAIL, 429, CHAPTER])
        self.assertEqual(result.status, "success")
        self.assertEqual(len(replay.requests), 3)
        self.assertTrue(any(call.args[0] >= 2.5 for call in delay.call_args_list))
        with ZipFile(self.output) as archive:
            chapter, = [name for name in archive.namelist() if "/Text/chapter-" in name]
            self.assertIn("初夏的阅读室", archive.read(chapter).decode())

    def test_timeout_budget_and_expired_authorization(self):
        result, _, _ = self.run_replay([DETAIL, TimeoutError(), CHAPTER])
        self.assertEqual(result.status, "success")
        for replies, limit in (([401], 200), ([403], 200), ([DETAIL], 1), ([DETAIL, 429, 429, 429], 200)):
            with self.subTest(replies=replies):
                result, _, _ = self.run_replay(replies, limit)
                self.assertEqual(result.status, "failed")
                self.assertFalse(result.outputs)

    def test_missing_chapter_never_becomes_complete(self):
        detail = DETAIL.replace(b"</div>", b'<a href="/forum/7/2.html">Missing</a></div>')
        result, _, _ = self.run_replay([detail, CHAPTER] + [b"<main>missing</main>"] * 3)
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.missing_chapters, ["Missing"])

    def test_explicit_grant_only_and_no_session_inputs(self):
        data = {"source": "esjzone", "book_id": "7"}
        jobs = Jobs(self.root)
        self.addCleanup(jobs.close)
        with self.assertRaises(JobError) as denied:
            jobs.submit("user", "trial", data)
        self.assertEqual(denied.exception.code, 403)
        self.assertEqual(jobs.list("user"), [])
        self.assertEqual(json.loads(payload(data, {"7"})), data)
        for change in ({"cookie": "unused"}, {"book_id": "8"}, {"session": "unused"},
                       {"source": "masiro"}, {"book_id": "7?token=unused"}, {"auto_purchase": True}):
            with self.subTest(change=change), self.assertRaises(JobError):
                payload(dict(data, **change), {"7"})

    def test_worker_publishes_only_anonymous_complete_book(self):
        data = {"source": "esjzone", "book_id": "7"}
        for replies, expected in (([DETAIL, CHAPTER], 0), ([403], 1)):
            with self.subTest(expected=expected), patch("src.sources.transport.source_opener",
                                                       return_value=Replay(replies)), patch("time.sleep"):
                self.assertEqual(convert(self.root, data), expected)
                self.assertIn((self.root / "phase").read_text("ascii"), {"reading", "writing"})
