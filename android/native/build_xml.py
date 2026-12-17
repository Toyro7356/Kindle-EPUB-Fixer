"""Build Android lxml wheels with private, page-aligned libxml2 and libxslt."""

import argparse
import base64
import csv
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.request
import zipfile

SOURCES = {
    "https://download.gnome.org/sources/libxml2/2.15/libxml2-2.15.4.tar.xz":
        "98087fd181d9070724f3fbc65c7377db03038eb92bd882374daff44940138821",
    "https://download.gnome.org/sources/libxslt/1.1/libxslt-1.1.45.tar.xz":
        "9acfe68419c4d06a45c550321b3212762d92f41465062ca4ea19e632ee5d216e",
    "https://files.pythonhosted.org/packages/7c/b6/bf9f4746ced527642368ca56a9afe7f8c640fbf672c0f3d64d90f3e0dc82b8c6/lxml-6.2.1.tar.gz":
        "6cb01e7459e7a99d0e446ef323ec4e2c50549407d606756d1ed5f3e0dc82b8c6",
}
TARGETS = {
    "arm64-v8a": "fae8cfd4d3910b6f978b22279fe820c0c6ba49d0ea20f7b106aa6130f1c8f355",
    "x86_64": "77a6a3325aff0a171c36c11c8c3b2204a53783a3d42c29cff10a5ddecee5bfb6",
}
MAVEN = "https://repo.maven.apache.org/maven2/com/chaquo/python/target/3.13.16-0"


def obtain(root: Path, url: str, checksum: str) -> Path:
    archive = root / url.rsplit("/", 1)[-1]
    if not archive.is_file() or hashlib.sha256(archive.read_bytes()).hexdigest() != checksum:
        with urllib.request.urlopen(url, timeout=90) as stream, archive.open("wb") as target:
            shutil.copyfileobj(stream, target)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != checksum:
        raise ValueError(f"Unexpected checksum for {archive.name}")
    return archive


def package(abi: str, root: Path, library: Path, out: Path) -> None:
    tag = "cp313-cp313-android_26_" + abi.replace("-", "_")
    metadata = "lxml-6.2.1.dist-info"
    source = root / "lxml-6.2.1"
    contents = {
        "lxml/etree.so": library.read_bytes(),
        f"{metadata}/METADATA": b"Metadata-Version: 2.1\nName: lxml\nVersion: 6.2.1\n",
        f"{metadata}/WHEEL": f"Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: {tag}\n".encode(),
        f"{metadata}/LICENSE": (source / "LICENSE.txt").read_bytes(),
        f"{metadata}/COPYING.xml": (root / "libxml2-2.15.4/Copyright").read_bytes(),
        f"{metadata}/COPYING.xslt": (root / "libxslt-1.1.45/Copyright").read_bytes(),
    }
    for path in sorted((source / "src/lxml").rglob("*.py")):
        if "tests" not in path.parts:
            contents[path.relative_to(source / "src").as_posix()] = path.read_bytes()
    record = io.StringIO()
    writer = csv.writer(record)
    for name, data in contents.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        writer.writerow((name, f"sha256={digest}", len(data)))
    writer.writerow((f"{metadata}/RECORD", "", ""))
    contents[f"{metadata}/RECORD"] = record.getvalue().encode()
    with zipfile.ZipFile(out / f"lxml-6.2.1-{tag}.whl", "w") as wheel:
        for name, data in contents.items():
            wheel.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)


def build(args: argparse.Namespace) -> None:
    out = args.out.resolve()
    root = out.parent / "xml"
    out.mkdir(parents=True, exist_ok=True)
    root.mkdir(exist_ok=True)
    for url, checksum in SOURCES.items():
        with tarfile.open(obtain(root, url, checksum)) as archive:
            archive.extractall(root, filter="data")
    suffix = ".exe" if os.name == "nt" else ""
    cmake = args.cmake.resolve() / "bin" / ("cmake" + suffix)
    ninja = cmake.with_name("ninja" + suffix)
    for abi, checksum in TARGETS.items():
        python = root / "target" / abi
        with zipfile.ZipFile(obtain(root, f"{MAVEN}/target-3.13.16-0-{abi}.zip", checksum)) as target:
            target.extractall(python)
        output = root / abi
        subprocess.run([
            cmake, "-G", "Ninja", "-S", Path(__file__).resolve().parent, "-B", output,
            f"-DCMAKE_MAKE_PROGRAM={ninja.as_posix()}",
            f"-DCMAKE_TOOLCHAIN_FILE={args.ndk.resolve().as_posix()}/build/cmake/android.toolchain.cmake",
            f"-DANDROID_ABI={abi}", "-DANDROID_PLATFORM=26", "-DCMAKE_BUILD_TYPE=Release",
            f"-DPYTHON_ROOT={python.as_posix()}", f"-DDEPS={root.as_posix()}",
        ], check=True)
        subprocess.run([cmake, "--build", output, "--target", "etree", "--parallel", "6"], check=True)
        package(abi, root, output / "etree.so", out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for argument in ("ndk", "cmake", "out"):
        parser.add_argument(f"--{argument}", type=Path, required=True)
    build(parser.parse_args())
