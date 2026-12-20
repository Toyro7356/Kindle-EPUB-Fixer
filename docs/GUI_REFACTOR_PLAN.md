# GUI Architecture / GUI 架构

The desktop app is a native WinUI 3 frontend over a Python EPUB backend.

桌面端是原生 WinUI 3 前端，核心 EPUB 处理由 Python 后端提供。

Windows 通过 JSON Lines、Android 通过进程内桥接使用同一套[任务接口](ENGINE_TASKS.md)。`source_service.py` 处理目录、搜索、报价复核和选卷导出。`task_context.py` 隔离任务路径和字体缓存。轻之国度仍从 `src.sources.lightnovel` 导入，站点专属的卷首与付费逻辑位于 `lightnovel_parts/`。客户端负责授权确认、文件选择和展示部分完成的原因。

## Goals / 目标

- Keep repair and conversion logic in `src/`.
- 修复和转制逻辑保留在 `src/`。
- Keep Windows UI code in `native/KindleEpubFixer.WinUI/`.
- Windows UI 代码集中在 `native/KindleEpubFixer.WinUI/`。
- Keep the backend protocol JSON-lines based and frontend-neutral.
- 后端协议保持 JSON-lines，避免绑定具体前端。
- Prefer simple XAML layouts with small code-behind files.
- 优先使用 XAML 布局，让 code-behind 保持小而清晰。

## Boundaries / 边界

### Backend / 后端

- EPUB unpacking, analysis, repair, validation, and web novel conversion.
- EPUB 解包、分析、修复、校验和网页小说转制。
- Emits events such as `version`, `progress`, `log`, `done`, and `error`.
- 输出 `version`、`progress`、`log`、`done`、`error` 等事件。
- No WinUI controls, Windows shell assumptions, or UI layout decisions.
- 不包含 WinUI 控件、Windows Shell 假设或界面布局决策。

### WinUI Frontend / WinUI 前端

- Navigation, file pickers, folder pickers, dialogs, notifications, and settings.
- 负责导航、文件选择、目录选择、弹窗、通知和设置。
- Runs the backend process and renders JSON-lines events.
- 启动后端进程并渲染 JSON-lines 事件。
- Stores per-user settings under `%LocalAppData%\KindleEpubFixer`.
- 用户设置保存在 `%LocalAppData%\KindleEpubFixer`。

## Current Pages / 当前页面

- Repair EPUB uses a queue with direct selection actions, a themed file details dialog, and an editable output folder.
- 「修复 EPUB」提供文件队列、选中项操作、随主题切换的详情弹窗和输出位置编辑。
- Conversion supports ESJZone, Masiro, and LightNovel.fun with separate sign-in details. The LightNovel.fun workflow uses volume selection, purchase confirmation, and an EPUB resource dialog.
- 「转制」支持切换 ESJZone、Masiro 和轻之国度，并分别保留登录信息。轻之国度支持选择卷、解锁确认与 EPUB 资源弹窗。
- Settings controls the app theme and font library.
- 「设置」提供应用主题和字体库管理。
- About: version and project information.
- 关于：版本和项目信息。

## Future Work / 后续方向

- Keep shared workflows in services instead of page code-behind.
- 共享流程沉到 service，避免页面代码膨胀。
- Keep future macOS or other frontends on the same backend protocol.
- 后续 macOS 或其他前端复用同一后端协议。
- Add small release smoke scripts only where they reduce manual packaging risk.
- 只在能减少发布风险时增加小型发布检查脚本。
