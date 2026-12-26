"""Run the extracted PWA bundle on this computer, using only Python's standard library."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import webbrowser


class PwaHandler(SimpleHTTPRequestHandler):
    # Windows file associations can otherwise turn JavaScript modules into text/plain.
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".wasm": "application/wasm",
        ".webmanifest": "application/manifest+json",
        ".svg": "image/svg+xml",
    }

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def serve(directory, port, open_browser):
    if not all((directory / name).is_file() for name in ("index.html", "sw.js", "engine.zip")):
        raise SystemExit(f"Missing PWA files in {directory}. Build or extract the entire bundle first.")
    handler = partial(PwaHandler, directory=str(directory.resolve()))
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Kindle EPUB Fixer  {url}  (Ctrl+C to stop)", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    serve(Path(__file__).resolve().parent / "www", args.port, not args.no_browser)
