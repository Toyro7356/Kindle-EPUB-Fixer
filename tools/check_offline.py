"""Run the engine suite from a checkout without connecting to any website."""

import os
from pathlib import Path
import sys
import tempfile
import unittest


def deny_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise AssertionError("Offline test attempted network access")


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    os.chdir(root)
    sys.addaudithook(deny_network)
    with tempfile.TemporaryDirectory() as work:
        os.environ["KINDLE_EPUB_FIXER_TEMP_DIR"] = work
        os.environ["KINDLE_EPUB_FIXER_FONT_DIRS"] = str(root / "fonts/common")
        suite = unittest.defaultTestLoader.discover("tests")
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
