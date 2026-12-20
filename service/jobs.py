"""Single-supervisor task store. Children never publish their own downloads."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid


MAX_INPUT = 512 * 1024


@dataclass(frozen=True)
class Limits:
    parallel: int = 2
    per_user: int = 1
    retained: int = 20
    seconds: int = 60
    disk: int = 64 * 1024**2
    output: int = 16 * 1024**2
    retention: int = 3600


class JobError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def payload(data, allowed_books=frozenset()):
    if isinstance(data, dict) and data.get("source") == "esjzone":
        book_id = data.get("book_id")
        if (set(data) != {"source", "book_id"} or not isinstance(book_id, str)
                or not re.fullmatch("[0-9]{1,18}", book_id) or book_id not in allowed_books):
            raise JobError(403, "book_not_permitted")
        return json.dumps(data, sort_keys=True).encode()
    if (not isinstance(data, dict) or not {"title", "text"} <= data.keys()
            or data.keys() - {"title", "author", "text"}
            or not all(isinstance(value, str) for value in data.values())):
        raise JobError(400, "invalid_input")
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    if len(encoded) > MAX_INPUT:
        raise JobError(413, "input_too_large")
    return encoded


class Jobs:
    def __init__(self, root: Path, limits=Limits(), *, allowed_books=()):
        self.limits = limits
        self.allowed_books = frozenset(allowed_books)
        self.active = {}
        self.pending_cleanup = set()
        self.items = root.resolve() / "items"
        self.items.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.database = sqlite3.connect(self.items.parent / "jobs.db", timeout=1)
        self.database.row_factory = sqlite3.Row
        self.database.execute("PRAGMA locking_mode=EXCLUSIVE")
        self.database.execute("PRAGMA secure_delete=ON")
        self.database.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, owner TEXT, request TEXT, digest TEXT, status TEXT,
            created REAL, expires REAL, UNIQUE(owner, request))""")
        with self.database:
            self.database.execute("UPDATE jobs SET status='failed', expires=? WHERE status='running'",
                                  (time.time() + limits.retention,))
        for row in self.database.execute("SELECT id FROM jobs WHERE status!='success'").fetchall():
            self._clear(row["id"])
        self.tick()

    def _folder(self, job):
        path = self.items / job
        if not re.fullmatch("[0-9a-f]{32}", job) or path.resolve().parent != self.items or path.is_symlink():
            raise JobError(404, "not_found")
        return path

    def _clear(self, job):
        folder = self._folder(job)
        try:
            if folder.exists():
                shutil.rmtree(folder)
            self.pending_cleanup.discard(job)
        except OSError:
            self.pending_cleanup.add(job)

    def _record(self, row):
        status = row["status"]
        phase = status
        if status == "running":
            phase = "starting"
            try:
                value = (self._folder(row["id"]) / "phase").read_text("ascii")
                if value in {"reading", "writing"}:
                    phase = value
            except FileNotFoundError:
                pass
        return {"id": row["id"], "status": status, "phase": phase,
                "created": row["created"], "expires": row["expires"]}

    def list(self, owner):
        return [self._record(row) for row in self.database.execute(
            "SELECT * FROM jobs WHERE owner=? ORDER BY created DESC", (owner,))]

    def get(self, owner, job):
        row = self.database.execute("SELECT * FROM jobs WHERE owner=? AND id=?", (owner, job)).fetchone()
        if row is None:
            raise JobError(404, "not_found")
        return self._record(row)

    def submit(self, owner, key, data):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key):
            raise JobError(400, "invalid_idempotency_key")
        key = hashlib.sha256(key.encode()).hexdigest()
        encoded = payload(data, self.allowed_books)
        digest = hashlib.sha256(encoded).hexdigest()
        row = self.database.execute("SELECT * FROM jobs WHERE owner=? AND request=?", (owner, key)).fetchone()
        if row:
            if row["digest"] != digest:
                raise JobError(409, "different_request")
            return self._record(row)
        records = self.list(owner)
        if (len(self.active) >= self.limits.parallel or len(records) >= self.limits.retained
                or sum(item["status"] == "running" for item in records) >= self.limits.per_user):
            raise JobError(429, "quota_reached")
        job = uuid.uuid4().hex
        folder = self._folder(job)
        with self.database:
            self.database.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,NULL)",
                                  (job, owner, key, digest, "running", time.time()))
        try:
            folder.mkdir(mode=0o700)
            (folder / "input.json").write_bytes(encoded)
            env = {name: os.environ[name] for name in ("SystemRoot", "WINDIR", "PATH", "LANG") if name in os.environ}
            env.update(TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
            process = subprocess.Popen(
                [sys.executable, "-I", str(Path(__file__).with_name("worker.py").resolve()), str(folder)],
                cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            self.active[job] = (process, time.monotonic())
        except OSError:
            self._finish(job, "failed")
        return self.get(owner, job)

    def _finish(self, job, status):
        child = self.active.pop(job, None)
        if child:
            process, _ = child
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdin.close()
        folder = self._folder(job)
        if status == "success":
            try:
                target = folder / "staged.epub"
                if not 0 < target.stat().st_size <= self.limits.output:
                    status = "failed"
                else:
                    target.replace(folder / "result.epub")
                    (folder / "phase").unlink(missing_ok=True)
            except OSError:
                status = "failed"
        if status != "success":
            self._clear(job)
        with self.database:
            self.database.execute("UPDATE jobs SET status=?,expires=? WHERE id=?",
                                  (status, time.time() + self.limits.retention, job))

    def tick(self, *, now=None):
        for job in list(self.pending_cleanup):
            self._clear(job)
        for job, (process, start) in list(self.active.items()):
            code = process.poll()
            if time.monotonic() - start >= self.limits.seconds:
                self._finish(job, "failed")
                continue
            try:
                size = sum(path.stat().st_size for path in self._folder(job).rglob("*") if path.is_file())
            except FileNotFoundError:
                continue
            if size > self.limits.disk:
                self._finish(job, "failed")
            elif code is not None:
                self._finish(job, "success" if code == 0 else "failed")
        cutoff = time.time() if now is None else now
        for row in self.database.execute("SELECT owner,id FROM jobs WHERE expires<=?", (cutoff,)).fetchall():
            self.delete(row["owner"], row["id"])

    def cancel(self, owner, job):
        if self.get(owner, job)["status"] == "running":
            self._finish(job, "cancelled")
        return self.get(owner, job)

    def delete(self, owner, job):
        self.cancel(owner, job)
        with self.database:
            self.database.execute("UPDATE jobs SET status='deleted',expires=0 WHERE id=?", (job,))
        self._clear(job)
        if job in self.pending_cleanup:
            return
        with self.database:
            self.database.execute("DELETE FROM jobs WHERE owner=? AND id=?", (owner, job))

    def download(self, owner, job):
        record = self.get(owner, job)
        if record["status"] != "success" or record["expires"] <= time.time():
            raise JobError(409, "not_available")
        return (self._folder(job) / "result.epub").read_bytes()

    def close(self):
        for job in list(self.active):
            self._finish(job, "failed")
        self.database.close()
