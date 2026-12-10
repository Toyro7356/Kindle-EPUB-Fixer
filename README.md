# Kindle EPUB Fixer

[![Python](https://img.shields.io/badge/python-3.15-blue.svg)](https://www.python.org/)
[![Release](https://img.shields.io/github/v/release/Toyro7356/Kindle-EPUB-Fixer)](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/latest)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Kindle EPUB Fixer 是面向 Kindle / Send to Kindle 的 EPUB 兼容性修复与网页小说转制工具。

Kindle EPUB Fixer repairs EPUB files for Kindle and Send to Kindle, and can also turn supported web novel sources into Kindle-friendly EPUB files.

## 核心原则 / Principles

- 尽量保留原书的排版、字体和结构意图，只修复明确的 Kindle 兼容性问题。
- Keep the original book design whenever possible, and repair only clear Kindle compatibility problems.
- 对普通可重排小说、漫画、固定版式和布局敏感内容采用不同处理强度。
- Use different repair levels for reflowable novels, comics, fixed-layout books, and layout-sensitive content.
- ESJZone 等网页来源先读取为统一小说对象，再交给独立 EPUB 生成管线。
- Web sources such as ESJZone are normalized into a shared novel model before EPUB generation.

## 功能 / Features

- EPUB 结构修复：OPF、XHTML、NCX、manifest、spine、语言元数据和基础资源引用。
- EPUB structure repair for OPF, XHTML, NCX, manifest, spine, language metadata, and resource links.
- 图片兼容：WebP 转换、封面引用修复、缺失或冲突资源路径修复。
- Image compatibility fixes, including WebP conversion, cover references, and broken or colliding paths.
- 字体兼容：保留可用字体，清理坏引用，必要时回落到 Kindle 字体或内置开源仿宋。
- Font handling that keeps valid embedded fonts, removes broken references, and falls back to Kindle fonts or bundled Zhuque Fangsong when needed.
- 保守的脚注、SVG、CSS transform 和固定版式处理，避免为单本书过度改写。
- Conservative handling for footnotes, SVG pages, CSS transforms, and fixed-layout content.
- 原生 WinUI 3 桌面界面，支持批量修复、日志查看和字体设置。在「转制」页可切换 ESJZone、Masiro 和轻之国度。
- Native WinUI 3 desktop app with batch repair, logs, font settings, and web-novel conversion.
- ESJZone：网页登录获取 Cookie、自动读取书籍信息和目录、可选章节范围、正文图片资源化、Kindle 友好 EPUB 输出。
- ESJZone support: web login cookie capture, metadata and TOC parsing, optional chapter ranges, image packaging, per-chapter scrambled-font embedding, and Kindle-friendly EPUB output.
- Masiro：登录态 Cookie 与浏览器 User-Agent 获取、章节范围、付费章节安全确认、图片资源化，以及 Kindle 友好 EPUB 输出。
- Masiro support: authenticated detail-page and chapter extraction, browser Cookie and User-Agent capture for Cloudflare sessions, chapter ranges, image packaging, and accessible-chapter-only conversion.
- 轻之国度：网页登录及会话校验、分卷选择、合并或独立 EPUB、封面与元数据、轻币解锁和 EPUB 资源下载入口。
- LightNovel.fun support: verified browser sessions, volume selection, merged or separate EPUBs, cover and metadata extraction, confirmed coin unlocks, and EPUB resource download links.
- ESJZone 特殊字体章节会自动提取并嵌入站点字体；普通章节不会额外套用特殊字体。
- ESJZone chapters with site-specific scrambled fonts automatically embed those fonts; ordinary chapters remain untouched.
- Web-novel fetching uses separate normal and slow chapter queues. Slow or timing-out chapters are retried without blocking the normal queue, and persistently failing chapters are skipped instead of aborting the whole book.
- Web-novel source adapters are registered through a shared pipeline so future sources can reuse chapter selection, fetching, asset handling, and EPUB generation.

## 使用 / Usage

### Windows GUI

下载 2.3.0 的 Windows x64 安装包并运行。 [下载 KindleEpubFixer-2.3.0-Setup.exe](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v2.3.0/KindleEpubFixer-2.3.0-Setup.exe)

Download and run the Windows x64 installer for 2.3.0. [Release notes](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/tag/v2.3.0)

- 在「修复 EPUB」页添加或拖入文件，设置输出位置并开始修复。完成后可在文件详情查看日志并打开输出文件夹。
- 在「转制」页选择书源，填入书籍地址和可选的章节范围。需要登录时可打开独立的网页登录窗口。
- 轻之国度网页登录后会验证 Cookie。在线小说可勾选整卷，合并或按卷生成 EPUB。付费章节与 EPUB 资源支持先查询轻币费用，再确认批量解锁。EPUB 资源帖会显示可用的下载链接，下载后可在「修复」页导入。
- 轻之国度的选卷弹窗支持全选、取消全选，并显示各卷的第一章和卷首识别结果。勾选「将第一章用作卷首」可提取封面和简介。取消勾选时使用站点提供的资料。
- 在「设置 → 应用主题」选择跟随系统、浅色或深色。
- On the Repair EPUB page, add or drop files, select the output folder, and start the repair. Open a file's details to read its log or open its output folder.
- On the Conversion page, select a source and enter a book URL and an optional chapter range. LightNovel.fun also supports choosing volumes and exporting them together or separately.
- For LightNovel.fun, sign in to access restricted content. Choose volumes and confirm any quoted coin cost. EPUB resource posts show the original posts and download links in a separate dialog.
- The LightNovel.fun volume dialog supports Select all and Clear selection. It shows each first chapter and lets you override whether the chapter supplies the cover and synopsis.
- Choose System, Light, or Dark in Settings.

本地构建安装包：

Build the installer locally:

```powershell
powershell -ExecutionPolicy Bypass -File build_winui.ps1
```

输出文件：

Artifacts:

```text
dist/KindleEpubFixer.Setup.exe
dist/KindleEpubFixer-<version>-Setup.exe
```

### Command Line

```bash
python main.py "input.epub"
python main.py "input.epub" "output.epub"
python main.py esjzone "https://www.esjzone.cc/detail/xxxx.html" "output.epub"
python -m src.backend_cli --novel-source masiro --novel-url "https://masiro.me/admin/novelView?novel_id=1308" --novel-cookie-file "masiro.cookie.txt" --novel-user-agent "<browser user agent>" --output-dir dist
```

Machine-readable backend commands also expose the shared web-novel source pipeline:

```bash
python -m src.backend_cli --novel-source esjzone --novel-url "https://www.esjzone.cc/detail/xxxx.html" --output-dir dist
python -m src.backend_cli --novel-source esjzone --novel-search "keyword" --novel-page 1
```

LightNovel.fun supports listing volume IDs, checking the login session, and exporting chosen volumes. Repeat `--novel-volume` to select multiple volumes. Use `--novel-split-volumes` to create separate files.

Use `--lightnovel-front-matter 36754=on` to treat volume 36754's first chapter as front matter or `--lightnovel-front-matter 36754=off` to use the site's metadata. Repeat the option to override multiple volumes.

```powershell
python -m src.backend_cli --lightnovel-check-session --novel-cookie-file "lightnovel.cookie.txt"
python -m src.backend_cli --novel-source lightnovel --novel-url "https://www.lightnovel.fun/cn/book/1338" --novel-list-volumes
python -m src.backend_cli --novel-source lightnovel --novel-url "https://www.lightnovel.fun/cn/book/1338" `
  --novel-volume 36754 --novel-volume 36747 --novel-split-volumes --output-dir dist
```

For paid LightNovel.fun chapters, use `--lightnovel-preview` with the chosen volumes to obtain a read-only quote. After checking the quote, the CLI accepts `--novel-auto-purchase --novel-max-purchase-cost <coins>`. For EPUB resource posts, volume discovery returns the accessible links and chapter IDs. Quote selected posts with repeated `--lightnovel-resource <chapter-id>`, then use `--lightnovel-unlock-resources` with those IDs and the confirmed purchase budget to refresh the download links.

Masiro requires a current login Cookie. Cloudflare may also bind the session to the browser User-Agent, so the WinUI login window captures and forwards both values. Automatic purchase is disabled by default. When enabled in WinUI, the app first previews the selected paid-chapter count, total cost, and account balance, then requires confirmation and locks the backend to that exact coin budget. A changed price stops the purchase.

Masiro requests use a conservative site-wide pace. An HTTP 429 response pauses all Masiro workers together, honors `Retry-After` when present, and retries after a bounded cooldown instead of immediately hammering the next chapters.

The CLI also requires an explicit hard budget when automatic purchase is enabled:

```powershell
python -m src.backend_cli --novel-source masiro --novel-url "https://masiro.me/admin/novelView?novel_id=10" `
  --novel-cookie-file "masiro.cookie.txt" --novel-user-agent "<browser user agent>" `
  --chapter-range 115-120 --novel-auto-purchase --novel-max-purchase-cost 6 --output-dir dist
```

Chapter fetching can be tuned when a source has slow pages:

```powershell
python -m src.backend_cli --novel-source esjzone --novel-url "https://www.esjzone.cc/detail/xxxx.html" `
  --chapter-workers 4 --slow-chapter-workers 2 --chapter-timeout 12 --slow-chapter-timeout 60 --chapter-retries 2
```

未指定输出路径时，结果会写入输入文件旁边的 `转换后` 文件夹。

When no output path is provided, the result is written to a `转换后` folder next to the input file.

## 开发 / Development

Windows 安装包使用 Python 3.15.2 和 `global.json` 指定的 .NET SDK 构建。

The Windows installer build uses Python 3.15.2 and the .NET SDK specified in `global.json`.

```bash
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m compileall -q src main.py main_backend.py build_backend.py
```

WinUI 构建需要 .NET 11 SDK。没有全局 SDK 时可安装到仓库本地。

WinUI builds require the .NET 11 SDK. Install it locally with the following command.

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_dotnet_sdk.ps1
```

## 文档 / Docs

- [处理流程 / Processing flow](docs/PROCESS_FLOW.md)
- [安装器 / Installer](docs/INSTALLER.md)
- [GUI 架构 / GUI architecture](docs/GUI_REFACTOR_PLAN.md)
- [字体库 / Font library](fonts/README.md)
- [贡献指南 / Contributing](CONTRIBUTING.md)

## 发布 / Release

Beta 版本从 `beta` 分支打签名 tag，正式版从 `main` 分支打签名 tag。GitHub Actions 会构建安装包并发布到对应 release。

Beta releases are tagged from `beta`; stable releases are tagged from `main`. GitHub Actions builds the installer and publishes the matching release.

Release notes for both stable and beta builds include all changelog entries from the current version back to the previous stable release. For example, `v2.3.0` includes the entries for `2.3.0` and `2.3.0-beta1`.

正式版与预发布版的说明均包含自上一个正式版以来的更新。例如 `v2.3.0` 包含 `2.3.0` 和 `2.3.0-beta1` 两段更新日志。

```bash
git tag -s v2.3.0-beta1 -m "release: v2.3.0-beta1"
git push origin beta v2.3.0-beta1

git tag -s v2.3.0 -m "release: v2.3.0"
git push origin main v2.3.0
```
