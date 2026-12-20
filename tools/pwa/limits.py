"""Build local synthetic books for the browser memory and cancellation matrix."""

from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmark_engine import generated_book
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter


def samples(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for case in ("long-fonts", "comic", "illustrated"):
        book = generated_book(case)
        path = folder / f"{case}.epub"
        KindleNovelEpubConverter(lambda message: None).convert(book, EpubConversionOptions(output_path=str(path)))
        print(case, path.stat().st_size, len(book.chapters))
    with ZipFile(folder / "too-many.epub", "w") as archive:
        for index in range(4097):
            archive.writestr(str(index), "")
    with ZipFile(folder / "too-big.epub", "w", ZIP_DEFLATED) as archive:
        for index in range(4):
            archive.writestr(str(index), bytes(33 * 1024**2))


if __name__ == "__main__":
    samples(Path(sys.argv[1]))
