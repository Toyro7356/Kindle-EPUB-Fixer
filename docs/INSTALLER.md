# Windows Installer / Windows 安装器

`build_winui.ps1` creates the Windows setup executable.

`build_winui.ps1` 会生成 Windows 安装包。

## Artifacts / 产物

```text
dist/KindleEpubFixer.Setup.exe
dist/KindleEpubFixer-<version>-Setup.exe
dist/KindleEpubFixer-<version>-Setup.exe.sha256
```

The installer embeds:

安装包内置：

- WinUI desktop app.
- WinUI 桌面程序。
- Python backend and private runtime in `Backend\`. The installer remains a single download.
- `Backend\` 目录中的 Python 后端及运行库，安装时无需另行下载。
- Bundled `fonts/` resources.
- 仓库内置 `fonts/` 字体资源。
- App assets and runtime files.
- 应用资源和运行时文件。

安装器和主程序内嵌同一套 16 至 256 像素的图标。桌面、开始菜单快捷方式和卸载列表使用按图标内容命名的 ICO，更新后安装器通知资源管理器刷新。已有任务栏固定项由 Windows 管理，仍显示旧图时可取消固定并从开始菜单重新固定。详见[图标说明](../android/art/README.md)。

安装窗口使用原生 WinUI 3 标题栏、目录选择器、复选框和进度条。Windows 11 下由系统绘制窗口圆角和可用的云母背景。进入安装、更新、重试和完成页面时遵循 Windows 的动画设置。安装器随系统切换浅色和深色。

The installer uses native WinUI 3 controls and follows Windows theme and animation settings. Windows 11 supplies rounded corners and Mica where available. Shortcuts and the installed apps list use a content-hashed copy of the multi-resolution icon.

安装程序会将界面和依赖解压到本次运行独用的临时目录，退出时清理。安装器与客户端内容相同的运行库只打包一次。静默安装和卸载无需启动 WinUI 界面。

The launcher extracts the setup UI into a temporary directory and removes it on exit. Identical runtime files are packaged once. Silent installation and removal run without loading the WinUI window.

## Behavior / 行为

- Per-user installer, defaulting to `%LocalAppData%\Programs\Kindle EPUB Fixer`.
- Stage files beside the installation folder before replacing the previous version. Cancelling during extraction keeps the previous application and user data.
- Build with `-BackendLayout onefile` to restore the earlier runtime layout. The frontend accepts both layouts.
- Use `powershell -File build_winui.ps1 -Isolated` for a test package under `build\isolated-installer`. Then run `powershell -File tools\test_windows_setup.ps1 -Previous <onefile-setup.exe>` to check extraction, cancellation, update, dependency loading and application removal. This test uses temporary application and data directories, skips desktop and registry changes and checks uninstall targets without running the system uninstaller.
- Add `-Sample build\roadmap\pwa-sample\local-canary.epub` to repair the [synthetic browser fixture](PWA.md) with the upgraded backend. The test prints the path to the isolated output for content checks.
- 当前是用户级安装器，默认安装到 `%LocalAppData%\Programs\Kindle EPUB Fixer`。
- Uses `asInvoker`, so the default path does not require administrator rights.
- 使用 `asInvoker`，默认路径不需要管理员权限。
- Supports custom install folders, overwrite update, Start menu shortcut, optional desktop shortcut, and uninstall.
- 图形安装器自动识别旧安装位置和快捷方式。新安装请使用空目录。覆盖更新会关闭应用并替换原安装目录的全部内容。
- App settings and user fonts live under `%LocalAppData%\KindleEpubFixer`.
- 应用设置和用户字体保存在 `%LocalAppData%\KindleEpubFixer`。
- Use `Get-FileHash -Algorithm SHA256` to compare the versioned installer with its release checksum.
- 可通过 `Get-FileHash -Algorithm SHA256` 核对版本化安装包和发行页上的校验文件。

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

签名标签触发 GitHub Actions 构建 Windows 安装包。`v3.0.0-beta5` 这类带连字符的标签会发布为预发布版。签名 APK 和网页版便携包的附加方式见[发布步骤](../CONTRIBUTING.md#发布--release)。

GitHub Actions builds the Windows installer for signed release tags. Tags with a hyphen are prereleases. See the [release steps](../CONTRIBUTING.md#发布--release) for attaching the signed Android APK and portable web app.
