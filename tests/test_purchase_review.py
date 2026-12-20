"""Offline decision model only. No account, web adapter or payment API."""

from dataclasses import dataclass, replace
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock


@dataclass(frozen=True)
class Quote:
    site: str
    owner: str = "sample-user"
    account: str = "sample-account"
    session_generation: int = 1
    book: str = "work"
    mode: str = "chapters"
    volumes: tuple[str, ...] = ("v1", "v2")
    items: tuple[tuple[str, int], ...] = (("first", 2), ("second", 3))
    currency: str = "test-unit"
    valid_until: int = 60


class Simulation:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.approval = None
        self.cancelled = False
        with self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS journal(
                site, account, book, item, state, PRIMARY KEY(site, account, book, item))""")
            self.db.execute("UPDATE journal SET state='unknown' WHERE state='sending'")

    def confirm(self, quote):
        if quote.site not in {"masiro", "lightnovel"} or not quote.items:
            return
        self.approval = quote
        self.cancelled = False

    def cancel(self):
        self.approval = None
        self.cancelled = True

    def submit(self, current, send, *, now=1):
        approved, self.approval = self.approval, None
        if not approved or current != approved or current.valid_until <= now or self.cancelled:
            return "invalid"
        for item, price in current.items:
            if self.cancelled:
                return "cancelled"
            key = (current.site, current.account, current.book, item)
            with self.db:
                claim = self.db.execute("INSERT OR IGNORE INTO journal VALUES (?,?,?,?,'sending')", key)
            if claim.rowcount != 1:
                return "blocked"
            try:
                verified = send(item, price)
            except ConnectionError:
                verified = False
            state = "confirmed" if verified is True else "unknown"
            with self.db:
                self.db.execute("UPDATE journal SET state=? WHERE site=? AND account=? AND book=? AND item=?",
                                (state, *key))
            if state != "confirmed":
                return state
        return "done"


class PurchaseReviewTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "simulated.db"
        self.model = Simulation(self.path)
        self.addCleanup(lambda: self.model.db.close())

    def restart(self):
        self.model.db.close()
        self.model = Simulation(self.path)

    def test_all_quote_changes_invalidate_original_confirmation(self):
        send = Mock(return_value=True)
        for site in ("lightnovel", "masiro"):
            quote = Quote(site)
            for fields in ({"volumes": ("v2", "v1")}, {"volumes": ("v2",)}, {"items": (("first", 5),)},
                           {"items": (("first", 1), ("second", 4))}, {"items": (("first", 2), ("other", 3))},
                           {"items": (("first", 2), ("second", 2))}, {"items": (("first", 2), ("second", 4))},
                           {"session_generation": 2}, {"account": "changed"}, {"owner": "other"},
                           {"book": "other"}, {"mode": "resource"}, {"currency": "another-unit"}):
                with self.subTest(site=site, fields=fields):
                    self.model.confirm(quote)
                    self.assertEqual(self.model.submit(replace(quote, **fields), send), "invalid")
                    self.assertEqual(self.model.submit(quote, send), "invalid")
        send.assert_not_called()

    def test_no_confirm_expired_cancelled_or_restarted(self):
        send = Mock(return_value=True)
        quote = Quote("lightnovel")
        self.assertEqual(self.model.submit(quote, send), "invalid")
        self.model.confirm(Quote("esjzone"))
        self.assertEqual(self.model.submit(Quote("esjzone"), send), "invalid")
        self.model.confirm(quote)
        self.assertEqual(self.model.submit(quote, send, now=61), "invalid")
        self.model.confirm(quote)
        self.model.cancel()
        self.assertEqual(self.model.submit(quote, send), "invalid")
        self.model.confirm(quote)
        self.restart()
        self.assertEqual(self.model.submit(quote, send), "invalid")
        send.assert_not_called()

    def test_duplicate_click_and_cancel_during_first_item(self):
        quote = Quote("masiro")

        def during_request(item, price):
            self.assertEqual(self.model.submit(quote, send), "invalid")
            self.model.cancel()
            return True

        send = Mock(side_effect=during_request)
        self.model.confirm(quote)
        self.assertEqual(self.model.submit(quote, send), "cancelled")
        self.model.confirm(quote)
        self.assertEqual(self.model.submit(quote, send), "blocked")
        send.assert_called_once_with("first", 2)

    def test_disconnect_or_crash_freezes_item_even_after_login(self):
        for site, error in (("masiro", ConnectionError()), ("lightnovel", InterruptedError())):
            quote = Quote(site)
            send = Mock(side_effect=error)
            self.model.confirm(quote)
            if isinstance(error, ConnectionError):
                self.assertEqual(self.model.submit(quote, send), "unknown")
            else:
                with self.assertRaises(InterruptedError):
                    self.model.submit(quote, send)
            self.restart()
            self.assertEqual(self.model.db.execute("SELECT state FROM journal WHERE site=?", (site,)).fetchone()[0],
                             "unknown")
            renewed = replace(quote, session_generation=2)
            self.model.confirm(renewed)
            self.assertEqual(self.model.submit(renewed, send), "blocked")
            send.assert_called_once_with("first", 2)

    def test_success_cannot_be_replayed(self):
        send = Mock(return_value=True)
        quote = Quote("lightnovel", mode="resource")
        self.model.confirm(quote)
        self.assertEqual(self.model.submit(quote, send), "done")
        self.assertEqual(self.model.submit(quote, send), "invalid")
        self.restart()
        self.model.confirm(quote)
        self.assertEqual(self.model.submit(quote, send), "blocked")
        self.assertEqual(send.call_count, 2)
