import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from web.browser_engine import preflight


class BrowserLimitsTests(unittest.TestCase):
    def test_lower_engine_limits_take_priority(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.epub"
            with ZipFile(path, "w") as archive:
                archive.writestr("first", b"123")
                archive.writestr("second", b"123")
            preflight(path)
            for key, limit in (("MAX_ENTRIES", 1), ("MAX_ENTRY_BYTES", 2), ("MAX_BOOK_BYTES", 5)):
                with self.subTest(key=key), patch("web.browser_engine." + key, limit):
                    with self.assertRaisesRegex(ValueError, "客户端"):
                        preflight(path)
