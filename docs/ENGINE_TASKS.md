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

完整修复将 `[识别]` 日志同步到 `TaskResult.recognition` 字符串列表。版式、书写方向和语言的依据与冲突只作提示，任务状态仍由实际产物、缺章和校验结果决定。

网页书源用 `NovelCatalog.preview()` 提供 `original_title`、`suggested_title`、`title`、`volumes`、`chapters` 和目录级 `conflicts`。书名和各卷的 `recognition` 包含 `confidence`（`high`、`medium` 或 `low`）、`basis`、`conflicts` 和 `summary`。轻之国度可先返回卷列表，再按需加载章节。

每卷的 `id` 用于选择，`parent_id` 和 `ancestors` 描述上级目录。界面用 `export_label` 作为可编辑建议，`resolved_label` 展示全选时的去重结果。实际生成由 `NovelCatalog.plan()` 按本次选择、改名和章节范围重新计算。遇到失效卷 ID 时重新加载目录，避免误选其他卷。

| 状态 | 含义 |
| --- | --- |
| `success` | 文件完成，没有关键校验错误或缺章。可有兼容性提示和按规则跳过的章节 |
| `partial` | 有文件，同时有失败、缺章或关键校验问题。导出前需检查 |
| `failed` | 没有完成文件且任务失败 |
| `cancelled` | 调用方取消。已完成文件仍在 outputs 中 |

结果使用 `dataclasses.asdict` 转换。下例使用占位文件名，真实路径由调用方映射。传给界面的消息须移除私密信息。

```json
{"status":"partial","outputs":["part-1.epub"],"warnings":[],"errors":[],"recognition":[],"missing_chapters":["第二章"],"skipped_chapters":["收费附录"]}
```

`warnings` 记录可保留的兼容性问题，`errors` 含校验异常和关键资源缺失。`missing_chapters` 仅含应取得却未取得的章节，`skipped_chapters` 记录按授权策略跳过的章节。
