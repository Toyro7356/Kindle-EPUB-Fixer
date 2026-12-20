"""One child process handles exactly one task in its own directory."""

import json
import os
from pathlib import Path
import sys
import threading


def watch_parent():
    if not os.read(0, 1):
        os._exit(1)


def run(folder):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    os.chdir(folder)
    source_file = folder / "input.json"
    data = json.loads(source_file.read_bytes())
    source_file.unlink()
    return convert(folder, data)


def convert(folder, data):
    from src.local_book import local_book
    from src.novel_source import NovelReadOptions
    from src.source_service import export_request
    from src.tasks import TaskConfig, run_task

    class OfflineSource:
        source_id = "offline"
        display_name = "本地文本"

        def read(self, url, options):
            return local_book(data["title"], data.get("author", ""), data["text"])

    def progress(event):
        if event.phase == "start":
            (folder / "phase").write_text("reading", "ascii")
        elif event.phase == "log" and event.message.startswith("Converting source"):
            (folder / "phase").write_text("writing", "ascii")

    target = folder / "staged.epub"
    if data.get("source") == "esjzone":
        from service.readonly import public_request
        request = public_request(data["book_id"], target)
    else:
        request = export_request(OfflineSource(), "", NovelReadOptions(), output=str(target))
    result = run_task(request, config=TaskConfig(work_dir=str(folder), font_dirs=()), progress=progress)
    return 0 if result.status == "success" and result.outputs == [str(target)] else 1


if __name__ == "__main__":
    threading.Thread(target=watch_parent, daemon=True).start()
    raise SystemExit(run(Path(sys.argv[1]).resolve()))
