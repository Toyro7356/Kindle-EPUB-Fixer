"""Local HTTP API for the isolated task supervisor."""

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets

from .jobs import JobError, Jobs, MAX_INPUT


def users_from_environment():
    try:
        users = json.loads(os.environ.pop("EPUB_SERVICE_USERS", ""))
        if (isinstance(users, dict) and users
                and all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", owner) and isinstance(key, str)
                        and re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", key) for owner, key in users.items())
                and len(set(users.values())) == len(users)):
            return users
    except ValueError:
        pass
    raise SystemExit("Configure distinct per-user access keys in EPUB_SERVICE_USERS.")


class LocalServer(HTTPServer):
    def service_actions(self):
        self.jobs.tick()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, format, *args):
        pass

    def _reply(self, code, value):
        binary = isinstance(value, bytes)
        body = value if binary else json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        if binary:
            self.send_header("Content-Type", "application/epub+zip")
            self.send_header("Content-Disposition", 'attachment; filename="result.epub"')
        else:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _submit(self, owner):
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            raise JobError(415, "json_required")
        size = int(self.headers.get("Content-Length", "-1"))
        if not 0 < size <= MAX_INPUT:
            raise JobError(413, "invalid_size")
        data = self.rfile.read(size)
        if len(data) != size:
            raise JobError(400, "incomplete")
        record = self.server.jobs.submit(owner, self.headers.get("Idempotency-Key", ""), json.loads(data))
        return 202, record

    def _route(self):
        header = self.headers.get("Authorization", "").encode("latin-1")
        owner = next((name for name, key in self.server.users.items()
                      if secrets.compare_digest(header, ("Bearer " + key).encode())), None)
        if not owner:
            raise JobError(401, "authentication_required")
        jobs = self.server.jobs
        jobs.tick()
        if self.path == "/jobs":
            if self.command == "GET":
                return 200, jobs.list(owner)
            if self.command == "POST":
                return self._submit(owner)
        match = re.fullmatch(r"/jobs/([0-9a-f]{32})(/result|/cancel)?", self.path)
        if match:
            job, action = match.groups()
            if self.command == "GET" and not action:
                return 200, jobs.get(owner, job)
            if self.command == "GET" and action == "/result":
                return 200, jobs.download(owner, job)
            if self.command == "POST" and action == "/cancel":
                return 200, jobs.cancel(owner, job)
            if self.command == "DELETE" and not action:
                jobs.delete(owner, job)
                return 200, {"deleted": True}
        raise JobError(404, "not_found")

    def do_GET(self):
        try:
            self._reply(*self._route())
        except JobError as error:
            self._reply(error.code, {"error": str(error)})
        except (ValueError, RecursionError):
            self._reply(400, {"error": "invalid_input"})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except OSError:
            self._reply(500, {"error": "storage_failure"})

    do_POST = do_GET
    do_DELETE = do_GET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--allow-esjzone", action="append", default=[], metavar="BOOK_ID",
                        help="Explicitly permit anonymous reads of this public, authorized book")
    args = parser.parse_args()
    users = users_from_environment()
    with LocalServer(("127.0.0.1", args.port), Handler) as server:
        server.users = users
        server.jobs = Jobs(args.state, allowed_books=args.allow_esjzone)
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever(poll_interval=0.1)
        except KeyboardInterrupt:
            pass
        finally:
            server.jobs.close()


if __name__ == "__main__":
    main()
