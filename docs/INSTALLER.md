# Windows Installer / Windows 安装器

`build_winui.ps1` creates the Windows setup executable.

`build_winui.ps1` 会生成 Windows 安装包。

## Artifacts / 产物

```text
dist/KindleEpubFixer.Setup.exe
dist/KindleEpubFixer-<version>-Setup.exe
```

The installer embeds:

安装包内置：

- WinUI desktop app.
- WinUI 桌面程序。
- Python backend executable.
- Python 后端可执行文件。
- Bundled `fonts/` resources.
- 仓库内置 `fonts/` 字体资源。
- App assets and runtime files.
- 应用资源和运行时文件。

从 3.0.0-beta1 起，安装器、主程序和快捷方式使用同一套 16 至 256 像素的图标。应用窗口在浅色与深色主题之间切换时更新图标。Windows 资源管理器和已固定的快捷方式由系统缓存，可能稍后才刷新。详见[图标说明](../android/art/README.md)。

The window follows the app theme. Windows shell shortcuts use the embedded multi-resolution icon.

## Behavior / 行为

- Per-user installer, defaulting to `%LocalAppData%\Programs\Kindle EPUB Fixer`.
- 当前是用户级安装器，默认安装到 `%LocalAppData%\Programs\Kindle EPUB Fixer`。
- Uses `asInvoker`, so the default path does not require administrator rights.
- 使用 `asInvoker`，默认路径不需要管理员权限。
- Supports custom install folders, overwrite update, Start menu shortcut, optional desktop shortcut, and uninstall.
- 支持自定义目录、覆盖更新、开始菜单快捷方式、可选桌面快捷方式和卸载。
- App settings and user fonts live under `%LocalAppData%\KindleEpubFixer`.
- 应用设置和用户字体保存在 `%LocalAppData%\KindleEpubFixer`。

## Build / 构建

```powershell
powershell -ExecutionPolicy Bypass -File build_winui.ps1
```

Install the .NET 11 SDK specified in `global.json` into the repository with the following command.

如果本机尚未安装 `global.json` 指定的 .NET 11 SDK，可以安装到仓库本地。

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_dotnet_sdk.ps1
```

## Silent Switches / 静默参数

```powershell
dist\KindleEpubFixer.Setup.exe /install /quiet /dir "C:\Path\Kindle EPUB Fixer" /no-start-menu
"C:\Path\Kindle EPUB Fixer\Uninstall.exe" /uninstall /quiet /keep-user-data
```

## Release / 发布

GitHub Actions 生成 Windows 安装包。Android 签名在本机完成，按 [Android 发布说明](../android/README.md) 核验证书后，将版本化 APK 和 SHA-256 文件上传到同一预发布。

Signed tags trigger GitHub Actions. Tags with a hyphen, such as `v2.1.0-beta2`, are published as prereleases. Stable tags, such as `v2.1.0`, are published as normal releases.

Stable and prerelease notes include the current version and all intervening changelog entries since the previous stable release.

正式版与预发布版的发布说明均汇总当前版本和上一个正式版之间的更新日志。

签名 tag 会触发 GitHub Actions。带连字符的 tag，例如 `v2.1.0-beta2`，会发布为 prerelease；正式 tag，例如 `v2.1.0`，会发布为普通 release。
