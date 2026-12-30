# Processing Flow / 处理流程

This document describes the repair and web-novel conversion boundaries.

本文说明 EPUB 修复与网页小说转制的处理边界。

## Repair Pipeline / 修复管线

Entry point: `src/core.py`

入口：`src/core.py`

1. Unpack the EPUB safely.
2. Locate OPF and manifest resources.
3. Analyze content structure and infer book type.
4. Build `BookProfile` and `ProcessingPlan`.
5. Run always-safe structure repairs.
6. Run novel compatibility repairs when applicable.
7. Run font compatibility handling.
8. Run reflow-only enhancements when layout is not sensitive.
9. Repack the EPUB.
10. Validate the output structure.

中文流程：

1. 安全解包 EPUB。
2. 定位 OPF 和资源清单。
3. 分析内容结构并推断书籍类型。
4. 构建 `BookProfile` 和 `ProcessingPlan`。
5. 执行始终安全的结构修复。
6. 在适用时执行小说兼容修复。
7. 执行字体兼容处理。
8. 只在布局不敏感时执行可重排增强修复。
9. 重新打包 EPUB。
10. 校验输出结构。

## Book Profile / 书籍画像

`BookProfile` describes layout signals. It does not directly rewrite content.

`BookProfile` 描述版式信号，本身不直接改写内容。

Important signals:

主要信号：

- fixed-layout metadata.
- 固定版式元数据。
- Viewports with a positive numeric width and height. Responsive settings such as `width=device-width` alone do not indicate fixed layout.
- 同时声明正数宽度和高度的固定画布占比。单独的 `width=device-width` 等响应式设置不会触发固定版式判断。
- SVG page ratio.
- SVG 页面占比。
- image-like page ratio.
- 图片化页面占比。
- vertical writing.
- 竖排特征。
- script usage.
- 脚本使用情况。
- Kobo or Adobe markers.
- Kobo 或 Adobe 标记。

`preserve_layout` becomes true when the book looks fixed-layout, image-heavy, vertical, or otherwise layout-sensitive.

当书籍看起来像固定版式、图片化、竖排或布局敏感内容时，会进入 `preserve_layout`。

The profile checks the OPF and spine before using page ratios. A text chapter with an SVG illustration counts separately from a full-page image. Style analysis follows active local stylesheet links and imports in the manifest, as well as embedded styles and style attributes. Only matching declarations are eligible for conversion.

引擎先检查 OPF 的版式声明和书脊中的单页覆盖设置，再结合正文页面比例区分插图小说和整页图片。竖排分析检查行内样式、内嵌样式表，以及清单中通过链接和 `@import` 引用的本地样式表。注释、字符串或类名中的“竖排”字样不会触发转换。

### Vertical text and page turns / 竖排与翻页

Beta 6 checks vertical text independently of fixed inserts. For reflowable Traditional Chinese novels with an RTL spine, the engine preserves the original CSS and page order. If over half the eligible characters use `vertical-rl` and at least 120 characters match, the engine can add `<meta name="primary-writing-mode" content="horizontal-rl"/>` inside OPF metadata. This hint is specific to Kindle. Existing writing mode declarations take precedence. A successful local preview does not guarantee the same result after personal document delivery.

Beta 6 单独判断正文竖排和固定插图。适用范围为原书语言标为 `zh`、`zh-TW`、`zh-Hant` 或 `zh-Hant-TW`，正文判断为繁中、全书可重排且书脊声明 `page-progression-direction="rtl"` 的小说。在可重排正文中，匹配 `vertical-rl` 的字符至少 120 个且占比超过一半时，可在 OPF 的 `metadata` 内加入下列 Kindle 提示。

```xml
<meta name="primary-writing-mode" content="horizontal-rl"/>
```

正文继续使用原 CSS，章节顺序不变。已有书写方向声明时不自动覆盖。含加密或签名清单时不加提示。仅统计线性阅读顺序中的正文，排除导航、单页固定版式和固定宽高的视口。匹配范围包括 `html`、`body` 和简单类选择器、行内声明及其本地样式表。复杂选择器、条件规则和完整 CSS 层叠仍需人工核对。书籍结构校验、Kindle Previewer 转换和实体设备下载后打开是三项不同的检查。

| `--direction-mode` | 处理行为 | Behavior |
| --- | --- | --- |
| `auto` | 默认。符合条件时保留繁中竖排并补充提示。其他适用的中文或韩文小说沿用横排兼容处理。 | Default. Add the hint when eligible and retain existing compatibility rules for other supported novels. |
| `preserve` | 保留原书写和翻页方向，符合条件时仍补充提示。 | Preserve writing and page directions and add the hint when eligible. |
| `horizontal` | 对符合条件的小说改用横排和从左往右翻页。已添加的同类提示会随横排转换移除。 | Prefer horizontal text and left-to-right turns for eligible novels. Remove the corresponding Kindle hint on conversion. |

日文、混排、语言不确定和整书固定版式不强制横排。三个客户端的完整修复均使用自动模式。另存横排副本时请从原书执行以下命令。已被改写为横排的文件缺少原始方向信息，无法可靠还原。

Japanese, mixed-language, uncertain and fixed-layout books retain their direction. All three clients default to automatic detection. To make a horizontal fallback copy, start with the original EPUB.

```powershell
.\.venv\Scripts\python.exe main_backend.py --input original.epub --output horizontal.epub --direction-mode horizontal
```

### Recognition details / 识别依据

The repair log describes layout, language and, when applicable, writing direction. Each entry includes the evidence, a confidence level and any conflicts. These levels describe the strength of deterministic rules. They do not estimate accuracy on unseen books.

完整修复时，日志中的 `[识别]` 记录给出版式和语言判断，遇到竖排时还说明是否调整书写方向。高、中、低表示规则证据的强弱。出现「请核对」时请对照原书检查，提示本身不会将任务标记为失败或部分完成。

## Processing Plan / 处理计划

`ProcessingPlan` makes repair decisions explicit:

`ProcessingPlan` 让修复分支显式化：

- `run_novel_compat_repairs`
- `run_reflow_repairs`
- `has_kobo_markers`
- `add_rtl_hint`
- `preserve_layout`

This prevents high-risk cleanup from being applied to layout-sensitive books.

这样可以避免高风险清理误伤布局敏感书籍。

## Safe Repairs / 安全修复

These repairs are designed to be low-risk:

这些修复默认风险较低：

- WebP conversion and image reference updates.
- WebP 转换和图片引用同步。
- XHTML structure repair.
- XHTML 结构修复。
- Language analysis compares the declared languages with script counts in reading-order chapters. Quotations and ruby pronunciations are excluded. Mixed or inconclusive evidence preserves the original tags and records the reason in the log.
- 语言判断按阅读顺序逐章统计字符，并对照 OPF 与章节的原语言标签。统计会跳过带标记的引文和注音。存在多语冲突或证据不足时，保留原标签并在日志中注明原因。
- cover reference repair.
- 封面引用修复。
- NCX hierarchy repair.
- NCX 层级修复。
- stale encryption metadata cleanup.
- 过期加密元数据清理。
- output validation.
- 输出校验。

## Reflow-Only Repairs / 仅可重排修复

These only run when the book is not layout-sensitive:

这些只在书籍不属于布局敏感内容时执行：

- high-risk CSS transform downgrade.
- 高风险 CSS transform 降级。
- simple SVG image-wrapper conversion.
- 简单 SVG 图片外壳转换。
- conservative footnote normalization.
- 保守脚注规范化。
- script and event-handler cleanup.
- 脚本和事件处理清理。
- Register referenced JPEG, PNG and GIF files missing from the manifest when their file signatures match. Keep missing body images visible in validation results.
- 对正文实际引用、文件头与扩展名相符的 JPEG、PNG 和 GIF 补登记清单。正文图片缺失时保留引用并报告。
- Remove missing stylesheet links on explicitly marked image-only covers. Remove a broken standalone CSS background only when the simple class selector is unused across the book. Preserve active rules, ambiguous paths and multi-layer backgrounds.
- 仅在明确标记的纯图封面清理失效的样式链接。对于单独引用缺失图片的背景声明，只有简单选择器中的类在全书均未使用时才清理。保留正在使用的样式、路径有歧义的引用和多层背景。

The intent is to fix common Kindle failures without flattening the author's layout.

目标是修复常见 Kindle 失败点，而不是抹平作者排版。

## Font Strategy / 字体策略

The font handler prefers this order:

字体处理优先级：

1. Valid embedded fonts from the EPUB.
2. EPUB 中有效的内嵌字体。
3. Kindle-recognized family names and generic families.
4. Kindle 可识别字体族和通用字体族。
5. User or bundled fonts when a real font file is needed.
6. 需要真实字体文件时，再使用用户字体或内置字体。

Bundled Zhuque Fangsong is used for Fangsong-style aliases when appropriate.

仿宋类别名在适用时会回落到内置朱雀仿宋。

On reflowable books the engine cross-checks the sfnt header and glyph tables before correcting a mislabeled TTF or OTF. It updates the manifest, CSS URLs and format hints together. This correction keeps the original outlines. It is skipped for protected packages and ambiguous base URLs.

对可重排书籍，引擎根据 sfnt 文件头和字形表交叉判断 TTF、OTF 是否错标。纠正扩展名时同步更新清单、样式引用和格式提示，保留原字形。遇到加密或签名元数据、基准地址有歧义时跳过此操作。

Kindle Previewer for Windows may run a separate 32-bit `FontValidator.exe`. If it reports a missing `MSVCR120.dll`, check the [Microsoft Visual C++ 2013 x86 runtime](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist#visual-studio-2013-vc-120-no-longer-supported). After fixing the dependency, retry the same file and inspect the per-book log. A success summary after dismissing a loader error does not establish successful font validation.

Windows 版 Kindle Previewer 可能调用单独的 32 位字体校验器。若提示缺少 `MSVCR120.dll`，检查微软 Visual C++ 2013 x86 运行库。补齐依赖后用同一份文件重试并核对单书日志。关闭加载错误弹窗后的成功汇总无法证明字体校验通过。

## Web Novel Pipeline / 网页小说管线

Web sources do not pass through the repair engine first.

网页来源不会先进入 EPUB 修复引擎。

Flow:

流程：

1. Source reader logs in or receives Cookie.
2. 书源读取器登录或接收 Cookie。
3. Reader extracts metadata, cover, TOC, chapters, and images.
4. 读取器提取元数据、封面、目录、章节和图片。
5. Reader returns a normalized `NovelBook`.
6. 读取器返回统一的 `NovelBook`。
7. Source-specific chapter CSS and assets, such as ESJZone scrambled fonts, are attached to the relevant chapters only.
8. 站点特定的章节 CSS 和资源（例如 ESJZone 混淆字体）只挂载到对应章节。
9. `KindleNovelEpubConverter` generates EPUB structure directly.
10. `KindleNovelEpubConverter` 直接生成 EPUB 结构。
11. The generated EPUB is validated.
12. 校验生成的 EPUB。

This keeps website-specific logic separate from Kindle EPUB generation.

这样可以把站点解析逻辑和 Kindle EPUB 生成逻辑分开。

## Web Novel Source Architecture

The web-novel path is split into reusable layers:

- `novel_source.py`: normalized book, chapter, asset, source, and read-option models.
- `novel_build.py`: shared build orchestration, chapter selection, normal/slow chapter scheduling, retry handling, and EPUB conversion handoff.
- `source_registry.py`: maps source ids such as `esjzone` to source adapters.
- `sources/esjzone/`: ESJZone adapter package with client, parser, asset, chapter processor, model, and source modules.
- `sources/masiro/`: authenticated Masiro adapter with Cookie/User-Agent HTTP access, detail and chapter parsing, and image packaging.
- `sources/lightnovel.py` retains the adapter entry point, volume orchestration and compatible imports. `lightnovel_parts/` contains client, models, parsing, front matter and purchase checks.
- `sources/content.py` provides the common image and HTML helpers. Each adapter keeps its own selectors, authentication and allowed skips.
- `tasks.py` returns output files, missing chapters, skipped chapters, errors and warnings. See [共享任务接口](ENGINE_TASKS.md). Independent volumes are written one at a time.
- `novel_epub.py`: site-independent EPUB writer.

A future website should implement a source adapter that returns `NovelBook` data and should reuse the shared chapter scheduler and EPUB writer instead of duplicating conversion logic.

## Chapter Fetch Scheduler

Web-novel chapter fetching uses two queues:

1. The normal queue handles ordinary chapters with `chapter_workers` workers and `chapter_timeout_seconds` timeout.
2. Chapters that time out, or explicitly report slow behavior, move to the slow queue.
3. The slow queue uses `slow_chapter_workers` workers and `slow_chapter_timeout_seconds` timeout, so slow chapters do not occupy normal queue slots.
4. Non-timeout failures retry up to `chapter_retries` times.
5. Chapters that still fail are skipped and logged by the scheduler. LightNovel.fun checks the selected chapter count before export and fails incomplete conversions.
6. Prepared chapters are written in original chapter order, even when fetches complete out of order.

Default values are conservative: 4 normal workers, 2 slow workers, 12 seconds for normal timeout, 60 seconds for slow timeout, and 2 retries.

## Web novel titles / 网页小说命名

Windows、Android 和网页版通过 `src/novel_catalog.py` 共用卷、章节和上级目录。轻之国度使用站点的卷 ID，ESJZone 读取作品目录内的分组和标题，真白萌结合目录数据中的父子关系与可见章节。无法可靠还原分卷时按原顺序平铺。卷 ID 只用于选择，不能当作导出卷号。

`src/novel_naming.py` 从书名首尾分离「【完结】」等状态标记。建议卷名尽量保留系列、卷号或范围、分册和版本。「外传 第３巻（下）【台版】」建议为 `外传 03 下 台版`，「第4～第6卷 合集」建议为 `04–06 合集`。孤立数字会参考同级卷号核对。原始名称、建议、识别依据、置信度和冲突提示供用户核对，手填名称优先。

选择分卷后按原站目录顺序导出。支持章节范围的界面中，合并导出从所选内容的第一章计数，分卷导出则每卷重新计数。只选一卷时可清空卷名。分卷结果的文件名和 EPUB 标题共用卷名，文件名另做字符和长度处理。合并多卷时保留上级目录和卷名，NAV 和 NCX 的层次一致。选中的完整卷名重复时追加 ` (2)` 等后缀，跳过已有名称。

Windows, Android and the web app share the catalog and naming rules for LightNovel.fun, ESJZone and Masiro. A source ID identifies a selection. The label comes from the original heading, its context and any manual edit. The preview explains ambiguous titles and duplicate labels. Chapters without reliable groups retain their original order.

A range applies to the selected chapters as a whole for a merged book and restarts in each volume for separate exports. Single-volume exports use the same name in the EPUB title and filename, subject to filesystem limits. Clear the label to use the book title alone. A merged book keeps parent folders and volume names in both NAV and NCX. Duplicate full labels receive suffixes such as ` (2)` in catalog order.

## ESJZone Scrambled Fonts / ESJZone 混淆字体

Some ESJZone chapters render readable text only through a page-specific `@font-face` data font.

部分 ESJZone 章节依赖每页特定的 `@font-face` data 字体才能显示正确文本。

For those chapters, the reader:

对应章节的读取器会：

1. Extract the `data:text/css` font rule from the chapter page.
2. 从章节页面提取 `data:text/css` 字体规则。
3. Decode the embedded WOFF2 font and save it as an EPUB font asset.
4. 解码内嵌 WOFF2 字体并保存为 EPUB 字体资源。
5. Add chapter-level CSS that references the packaged font through a relative EPUB path.
6. 添加章节级 CSS，通过 EPUB 相对路径引用已打包字体。
7. Apply the font only to the affected chapter body.
8. 只对受影响章节正文套用该字体。

The extracted font is normalized for reading engines: WOFF2 compression is removed, CID-keyed CFF markers are converted away when present, and GSUB substitution tables are dropped so Kindle/Calibre render the same scrambled cmap glyphs as the web page instead of partially substituting them back.

Chapters without such a font keep the normal generated styling and receive no extra font asset.

没有此类字体的章节保持普通生成样式，不会额外添加字体资源。

## Masiro Authentication and Access

Masiro pages require an authenticated browser session. The desktop login window captures the site Cookie and the matching browser User-Agent because Cloudflare may validate both values. The backend uses those values only for Masiro requests.

The adapter reads metadata from `novelView`, collects chapter links from the episode lists or embedded chapter JSON, and extracts readable content from `.box-body.nvl-content`. Automatic purchase is disabled by default, so priced entries are skipped without a request.

When the user enables automatic purchase, WinUI first runs a read-only preview for the selected range. It shows the paid chapter count, total cost, and account balance, and requires an explicit confirmation. The confirmed total becomes a backend hard budget. For each priced chapter, the backend verifies the official payment page fields and CSRF token before posting to `/admin/pay`; it stops if the price or chapter id changes. Ambiguous network responses are verified with a read-only chapter request and are never retried as another payment POST.

Masiro also applies a source-wide request gate: at most two normal chapter workers are used, request starts are spaced apart, and any HTTP 429 response creates one shared cooldown for all workers. The client honors `Retry-After` when supplied and otherwise uses bounded increasing delays.

## LightNovel.fun / 轻之国度

- The embedded browser captures the site Cookie and its current session key. The backend verifies the server-side session before using it for authenticated access.
- 内置浏览器读取站点 Cookie 与当前会话信息，后端向服务器验证登录态。
- The adapter reads the site's `work_type.code` to distinguish online novels from EPUB resource posts. Online novels reuse the chapter scheduler and EPUB writer, with volume selections and merged or separate output. Merged EPUBs include nested volume entries in both NAV and NCX.
- 适配器根据站点的作品类型区分在线小说与 EPUB 资源帖。在线小说复用章节调度与生成管线，合并版的 NAV、NCX 均包含分卷目录。
- For online novels, the adapter detects front matter from the first chapter's title or synopsis and accepts per-volume overrides. If only a synopsis suggests front matter, the existing site cover takes priority over an unmarked illustration.
- 在线小说通过首章标题或简介识别卷首，支持逐卷手动覆盖。只有简介线索时，已有站点封面优先于未标明用途的插图。
- EPUB resource posts return authorized download links and access status to the UI. External download pages open in the browser.
- EPUB 资源帖向界面返回当前账户可访问的链接与权限状态，外部下载页面通过浏览器打开。
- For both types, paid content is quoted before confirmation. The backend rechecks access, balance when provided, and prices before submitting purchases, then confirms that each chapter is unlocked.
- 两种类型的付费内容均先查询费用，经确认后复查权限、可读余额和价格，逐项解锁并验证结果。
