import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from zipfile import ZipFile

from service.jobs import JobError, Jobs, Limits


SAMPLE = {"title": "离线示例", "author": "示例作者", "text": "# 起点\n初夏的阅读室\n# 终点\n再见"}


class JobServiceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.jobs = Jobs(self.root)
        self.addCleanup(lambda: self.jobs.close())

    def restart(self):
        self.jobs.close()
        self.jobs = Jobs(self.root)

    def wait(self, owner, job):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            self.jobs.tick()
            record = self.jobs.get(owner, job)
            if record["status"] != "running":
                return record
            time.sleep(0.02)
        self.fail("Task did not finish")

    def test_duplicate_refresh_isolation_and_restart(self):
        first = self.jobs.submit("one", "request-1", SAMPLE)
        self.assertEqual(self.jobs.submit("one", "request-1", SAMPLE)["id"], first["id"])
        with self.assertRaises(JobError):
            self.jobs.submit("one", "request-1", dict(SAMPLE, title="不同"))
        second = self.jobs.submit("two", "request-1", dict(SAMPLE, text="# 另一章\n独立正文"))
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len({process.pid for process, _ in self.jobs.active.values()}), 2)
        self.assertEqual([item["id"] for item in self.jobs.list("one")], [first["id"]])
        self.assertEqual(self.wait("one", first["id"])["status"], "success")
        self.assertEqual(self.wait("two", second["id"])["status"], "success")
        self.restart()
        for operation in (self.jobs.get, self.jobs.download, self.jobs.delete, self.jobs.cancel):
            with self.assertRaises(JobError) as denied:
                operation("two", first["id"])
            self.assertEqual(denied.exception.code, 404)
        for owner, record, text in (("one", first, "初夏的阅读室"), ("two", second, "独立正文")):
            data = self.jobs.download(owner, record["id"])
            with ZipFile(io.BytesIO(data)) as archive:
                pages = [archive.read(name).decode() for name in archive.namelist() if "/Text/chapter-" in name]
                self.assertIn(text, pages[0])
            self.assertNotIn(text, json.dumps(self.jobs.list(owner), ensure_ascii=False))
        self.assertEqual(self.jobs.submit("one", "request-1", SAMPLE)["id"], first["id"])
        self.jobs.delete("one", first["id"])
        self.assertEqual(self.jobs.list("one"), [])

    def test_cancel_failure_and_restart_never_expose_staging(self):
        job = self.jobs.submit("one", "cancel-1", SAMPLE)["id"]
        with self.assertRaises(JobError):
            self.jobs.download("one", job)
        self.assertEqual(self.jobs.cancel("one", job)["status"], "cancelled")
        self.assertEqual(self.jobs.submit("one", "cancel-1", SAMPLE)["status"], "cancelled")
        failed = self.jobs.submit("one", "fail-1", dict(SAMPLE, text="# 空白章"))["id"]
        self.assertEqual(self.wait("one", failed)["status"], "failed")
        interrupted = self.jobs.submit("one", "restart-1", SAMPLE)["id"]
        self.jobs.active[interrupted][0].wait(timeout=20)
        self.restart()
        self.assertEqual(self.jobs.get("one", interrupted)["status"], "failed")
        for identifier in (job, failed, interrupted):
            with self.assertRaises(JobError):
                self.jobs.download("one", identifier)
            self.assertFalse((self.root / "items" / identifier).exists())

    def test_quotas_and_expiry(self):
        self.jobs.limits = Limits(seconds=0, retention=1)
        job = self.jobs.submit("one", "slow", SAMPLE)["id"]
        self.jobs.tick()
        self.assertEqual(self.jobs.get("one", job)["status"], "failed")
        self.jobs.tick(now=time.time() + 5)
        self.assertEqual(self.jobs.list("one"), [])
        self.jobs.limits = Limits(disk=1)
        self.assertEqual(self.wait("one", self.jobs.submit("one", "full", SAMPLE)["id"])["status"], "failed")
        self.jobs.limits = Limits(parallel=1)
        job = self.jobs.submit("one", "ok", SAMPLE)["id"]
        with self.assertRaises(JobError):
            self.jobs.submit("two", "busy", SAMPLE)
        self.assertEqual(self.wait("one", job)["status"], "success")
        self.jobs.tick(now=time.time() + 86400)
        with self.assertRaises(JobError):
            self.jobs.download("one", job)
        self.assertFalse((self.root / "items" / job).exists())

    def test_interrupted_supervisor_recovers_without_publishing(self):
        job = self.jobs.submit("one", "disconnect", SAMPLE)["id"]
        child, _ = self.jobs.active.pop(job)
        child.stdin.close()
        self.assertNotEqual(child.wait(timeout=15), 0)
        self.restart()
        self.assertEqual(self.jobs.get("one", job)["status"], "failed")
        self.assertFalse((self.root / "items" / job).exists())
        with self.assertRaises(JobError):
            self.jobs.download("one", job)
