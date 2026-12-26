"""Assemble the standalone, same-origin web application."""

import argparse
import hashlib
import io
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
PYODIDE = "314.0.8"
DIGESTS = {
    "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
    "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "brotli-1.2.0-cp314-cp314-pyemscripten_2026_0_wasm32.whl":
        "250b89ac0e72d89fb22b1c484e680637fd10d13ca096821b687d6de923cede33",
    "fonttools-4.62.1-py3-none-any.whl": "0d1516e073fd0a8d8e6d9af46417b6a26209a42518024a18f7085e72d2599605",
    "lxml-6.1.3-cp314-cp314-pyemscripten_2026_0_wasm32.whl":
        "6a0b98f57a538cb6af4868c3499efec2bb52f7ed59fed94b7fbf195d6e40281f",
    "pillow-12.2.0-cp314-cp314-pyemscripten_2026_0_wasm32.whl":
        "e29838b7a756e4ee0f27a9cfa9a387ee0dfa2e9dd44be2dd595130b9f9d93ac3",
}


def runtime_files(source, download):
    for name, expected in DIGESTS.items():
        path = source / name
        if path.is_file():
            data = path.read_bytes()
        elif download:
            with urlopen(f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE}/full/{name}", timeout=90) as response:
                data = response.read(32 * 1024**2)
        else:
            raise FileNotFoundError(f"Missing {name}. Supply --runtime or use --download.")
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Incorrect Pyodide {PYODIDE} file: {name}")
        if not path.exists():
            source.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        yield "runtime/" + name, data


def engine():
    excluded = {"backend_cli", "source_registry", "source_service", "masiro", "esjzone"}
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for path in sorted((ROOT / "src").glob("*.py")):
            if path.stem not in excluded:
                archive.writestr(ZipInfo("src/" + path.name), path.read_bytes(), compress_type=ZIP_DEFLATED)
        # Only package the passive parsers. Exclude clients, sessions and purchases.
        for name in ("content.py", "esjzone/parser.py", "esjzone/models.py", "esjzone/assets.py",
                     "esjzone/html_utils.py", "masiro/parser.py", "masiro/models.py"):
            path = ROOT / "src/sources" / name
            archive.writestr(ZipInfo("src/sources/" + name), path.read_bytes(), compress_type=ZIP_DEFLATED)
        for name in ("browser_engine.py", "preview.py", "webpage.py"):
            archive.writestr(ZipInfo(name), (WEB / name).read_bytes(), compress_type=ZIP_DEFLATED)
    return output.getvalue()


def icon(size):
    output = io.BytesIO()
    with Image.open(ROOT / "android/art/smile/original.png") as image:
        image.resize((size, size), Image.Resampling.LANCZOS).save(output, "PNG")
    return output.getvalue()


def maskable_icon():
    layers = ROOT / "android/app/src/main/res/drawable-xxxhdpi"
    output = io.BytesIO()
    with (Image.open(layers / "launcher_smile_back.webp") as back,
          Image.open(layers / "launcher_smile_face.webp") as face):
        icon = Image.alpha_composite(back.convert("RGBA"), face.convert("RGBA"))
        icon.resize((512, 512), Image.Resampling.LANCZOS).save(output, "PNG")
    return output.getvalue()


def build(source, output, download=False, bundle=None):
    files = dict(runtime_files(source, download))
    files["engine.zip"] = engine()
    for name in ("index.html", "style.css", "app.js", "bundle.js", "library.js", "reader.js",
                 "backup.js", "backup-worker.js", "web-import.js", "web-source.js", "web-helper.js",
                 "worker.js", "offline.js", "manifest.webmanifest"):
        files[name] = (WEB / name).read_bytes()
    files["icon-192.png"] = icon(192)
    files["icon-512.png"] = icon(512)
    files["maskable.png"] = maskable_icon()
    files["library.svg"] = (ROOT / "android/art/library.svg").read_bytes()
    files["LICENSE.txt"] = (ROOT / "LICENSE").read_bytes()
    worker = (WEB / "sw.js").read_text("utf-8")
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    version = hashlib.sha256((json.dumps(hashes, sort_keys=True) + worker).encode()).hexdigest()[:24]
    files["index.html"] = files["index.html"].replace(b"__BUILD_ID__", version.encode())
    hashes["index.html"] = hashlib.sha256(files["index.html"]).hexdigest()
    files["sw.js"] = (worker.replace("__BUILD_ID__", version)
                      .replace("__ASSET_DIGESTS__", json.dumps(hashes))
                      .replace("__OFFLINE_HTML__", json.dumps(files["index.html"].decode("utf-8")))
                      .encode("utf-8"))
    for name, data in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    print(f"{len(files)} files, {sum(map(len, files.values())):,} bytes in {output}")
    if bundle:
        bundle.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(bundle, "w", compression=ZIP_DEFLATED) as archive:
            archive.write(ROOT / "tools/pwa/serve.py", "start.py")
            for name, data in files.items():
                archive.writestr("www/" + name, data)
        print(f"Extract {bundle} and run python start.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, help="Directory containing the pinned Pyodide files")
    parser.add_argument("--download", action="store_true", help="Fetch missing locked runtime files at build time")
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "pwa")
    parser.add_argument("--bundle", type=Path, help="Also write a portable ZIP with a local launcher")
    parser.add_argument("--serve", action="store_true", help="Serve the build at http://127.0.0.1:8010/")
    args = parser.parse_args()
    runtime = args.runtime or ROOT / "build" / f"pyodide-{PYODIDE}"
    if args.runtime is None and not runtime.exists():
        previous = ROOT / "build/pwa/runtime"
        if all((previous / name).is_file() for name in DIGESTS):
            runtime = previous
    build(runtime, args.output, args.download, args.bundle)
    if args.serve:
        from pwa.serve import serve
        serve(args.output, 8010, True)
