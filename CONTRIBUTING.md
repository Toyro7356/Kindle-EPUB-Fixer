# Contributing / 贡献指南

谢谢你参与 Kindle EPUB Fixer。

Thank you for contributing to Kindle EPUB Fixer.

## 方向 / Direction

- 修复通用 Kindle / Send to Kindle 兼容性问题，不为单本书写硬编码特判。
- Fix general Kindle and Send to Kindle compatibility issues. Do not hard-code one specific book.
- 保留原书的语义、排版、字体和结构意图。
- Preserve the original book semantics, layout, fonts, and structure whenever possible.
- 对固定版式、漫画、复杂 SVG、脚注和字体处理保持保守。
- Be conservative around fixed layout, comics, complex SVG, footnotes, and fonts.
- 网页小说来源应先转成统一小说模型，再交给转换管线。
- Web novel sources should normalize data into the shared novel model before EPUB generation.

## 分支 / Branches

- `main`: stable releases.
- `main`: 正式版分支。
- `beta`: prerelease and active integration.
- `beta`: 测试版和日常集成分支。
- Feature branches should start from `beta` unless the change is an urgent release fix.
- 功能分支默认从 `beta` 拉出，除非是正式版紧急修复。

Recommended tag names:

推荐 tag 命名：

```text
v3.0.0-beta4
v3.0.0
```

## 开发环境 / Development

```bash
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m compileall -q src main.py main_backend.py build_backend.py
```

WinUI build:

```powershell
powershell -ExecutionPolicy Bypass -File build_winui.ps1
```

If no .NET SDK is available:

如果没有 .NET SDK：

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_dotnet_sdk.ps1
```

## 命令行与技术文档 / CLI and technical references

修复例子会将副本写到指定路径。省略输出参数时，默认目录为原书旁的 `转换后`。更多参数见命令行帮助。

Specify a separate output path for the repaired copy. If omitted, the default folder is `转换后` beside the input book.

```sh
python main.py "input.epub" "output.epub"
python -m src.backend_cli --help
python -m src.backend_cli --novel-source esjzone --novel-search "keyword" --novel-page 1
python -m src.backend_cli --novel-source lightnovel --novel-url "https://www.lightnovel.fun/cn/book/1338" --novel-list-volumes
```

使用 Mihomo 的 Fake IP 模式时，可在 Windows 的「设置 → 网络」中开启「兼容 Fake IP」，或为单次书源命令添加 `--allow-fake-ip`。此选项默认关闭。开启后，书源、外部图片及图片重定向不受 IP 网段限制，任何图床域名都可解析到本机或内网。请仅转制可信内容。HTTPS 证书校验和书源 Cookie 隔离仍然生效。

For Mihomo Fake IP mode, enable “兼容 Fake IP” under “设置 → 网络” on Windows or add `--allow-fake-ip` to a single backend command. This option is off by default. It allows sources, external images from any host, and image redirects to resolve to any IP, including loopback and private networks. Use it only with trusted content. HTTPS certificate checks and source cookie restrictions still apply.

- [处理流程 / Processing](docs/PROCESS_FLOW.md) · [字体 / Fonts](fonts/README.md)
- [Windows 安装器 / Installer](docs/INSTALLER.md) · [Android 构建与签名 / Android builds and signing](android/README.md)
- [桌面界面 / Desktop UI](docs/GUI_REFACTOR_PLAN.md) · [图标 / Icons](android/art/README.md)

## 验证 / Validation

安装 `requirements.txt` 后，在仓库根目录执行 `.\.venv\Scripts\python.exe -W error tools/check_offline.py`。
日常测试禁止联网，数据在临时目录生成。分支和拉取请求运行 `offline.yml`，无需签名或打包。

After installing the declared dependencies, run `python -W error tools/check_offline.py` from the repository root.
The offline job tests branches and pull requests without signing or uploading artifacts.

共享接口和分平台测试见[任务接口](docs/ENGINE_TASKS.md)、[浏览器离线验收](docs/PWA.md)、[本地任务服务](docs/TASK_SERVICE.md)及[性能决策](docs/ENGINE_PERFORMANCE.md)。

Choose checks that match the risk of the change:

按改动风险选择验证：

- Python backend changes: compile the backend and run targeted EPUB conversion checks.
- Python 后端改动：编译后端并跑相关 EPUB 转换检查。
- WinUI changes: build the WinUI project and check the touched workflow.
- WinUI 改动：构建 WinUI，并检查受影响流程。
- Release changes: run `build_winui.ps1` or let the tag workflow build the installer.
- 发布改动：运行 `build_winui.ps1`，或交给 tag workflow 构建安装包。

Useful commands:

常用命令：

```bash
python tools/audit_samples.py --report build/audit-report.json --output-dir build/audit-output
python tools/previewer_compare.py "input.epub" --keep-workdir build/previewer-debug
```

## 提交 / Commits

Use short, concrete commit messages:

提交信息保持简短明确：

```text
fix: preserve embedded title fonts
feat: add ESJZone EPUB importer
docs: refresh bilingual release notes
release: v3.0.0-beta4
```

## 发布 / Release

测试版从 `beta` 发布，正式版先合并到 `main`。更新各端版本号和 [中文首页](README.md)、[英文首页](README.en.md) 的下载链接。在 [中文日志](CHANGELOG.md) 和 [英文日志](CHANGELOG.en.md) 使用相同的 `## [版本号] - YYYY-MM-DD` 标题。发行页汇总自上一正式版以来的中文条目，链接到该标签的英文日志。

Tag prereleases on `beta` and stable releases on `main` after merging. Update all app versions, download links in both READMEs, and matching headings in both changelogs. The release page includes the Chinese entries since the previous stable release and links to the English changelog at that tag.

按 [Android 签名说明](android/README.md#发布签名) 在本机签名并核验证书。下例以临时标签传递已签名的 APK，发布标签的签名覆盖其 SHA-256。工作流验证摘要后将 APK、Windows 安装包和校验文件附在同一发行页。仅发布 Windows 时可省略 APK 和摘要，照常签署提交和标签。

Sign and verify the APK locally first. The temporary tag points to the public APK outside the branch history. Actions checks the digest recorded in the signed release tag before attaching it. Omit the APK and digest for Windows-only releases.

```powershell
$version = "3.0.0-beta4"
$apk = "dist/android/KindleEpubFixer-$version-Android.apk"
$digest = (Get-FileHash -LiteralPath $apk -Algorithm SHA256).Hash.ToLowerInvariant()
$blob = git hash-object -w --no-filters -- $apk
$ref = "refs/tags/apk/$digest"
git commit -S -m "release: v$version"
git tag -s "v$version" -m "release: v$version" -m "Android-APK-SHA256: $digest"
git push --atomic origin beta "refs/tags/v$version" "${blob}:$ref"
```

核对发行页、下载及校验文件后，仅移除本次传输的临时标签。重跑工作流时可从发行页取回原 APK。

After verifying the published downloads and checksums, remove only the temporary tag for this upload. Reruns can reuse the published APK.

```powershell
git push "--force-with-lease=${ref}:$blob" origin ":$ref"
```
