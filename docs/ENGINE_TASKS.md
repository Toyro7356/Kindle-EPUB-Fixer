# 共享任务接口

命令行沿用 JSON Lines。成功和部分完成以 `done` 结束，保留 `output`、`outputs`，退出码分别为 0、3。失败和取消以 `error` 结束，退出码分别为 1、130。非法参数为 2。设置 `KINDLE_EPUB_FIXER_CANCEL_FILE` 后创建该文件可请求协作取消。

在工作线程中同步调用 `src.tasks.run_task(request, progress=..., stopped=...)`。调用方持有来源和取消状态。旧的 `process_epub`、`build_novel_epub(s)`、`read_books` 仍返回原有类型。

```python
from src.tasks import RepairRequest, ConversionRequest, run_task
from src.novel_build import NovelBuildOptions
from src.source_registry import create_novel_source

request = RepairRequest("example.epub", "fixed.epub")
result = run_task(request)
source = create_novel_source("esjzone")
conversion = ConversionRequest(source, NovelBuildOptions("https://www.esjzone.cc/detail/1.html"))
```

进度 `phase` 使用 `start`、`log`、`output` 和 `finish`。每个完成的文件触发一次 `output`。取消回调返回真后，保留已经完成的文件，清理未写完的文件。取消不能撤回先前已确认的站点操作。

| 状态 | 含义 |
| --- | --- |
| `success` | 文件完成，没有关键校验错误或缺章。可有兼容性提示和按规则跳过的章节 |
| `partial` | 有文件，同时有失败、缺章或关键校验问题。导出前需检查 |
| `failed` | 没有完成文件且任务失败 |
| `cancelled` | 调用方取消。已完成文件仍在 outputs 中 |

结果使用 `dataclasses.asdict` 转换。下例使用占位文件名，真实路径由调用方映射。传给界面的消息须移除私密信息。

```json
{"status":"partial","outputs":["part-1.epub"],"warnings":[],"errors":[],"missing_chapters":["第二章"],"skipped_chapters":["收费附录"]}
```

`warnings` 记录可保留的兼容性问题，`errors` 含校验异常和关键资源缺失。`missing_chapters` 仅含应取得却未取得的章节，`skipped_chapters` 记录按授权策略跳过的章节。
