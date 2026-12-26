<picture>
  <source media="(prefers-color-scheme: dark)" srcset="android/art/reader-dark.png">
  <img src="android/art/reader-light.png" alt="Kindle EPUB Fixer" width="112" height="112">
</picture>

# Kindle EPUB Fixer

**简体中文** · [English](README.en.md) · [更新日志](CHANGELOG.md) · [反馈问题](https://github.com/Toyro7356/Kindle-EPUB-Fixer/issues)

修复 EPUB 中可能导致 Send to Kindle 发送失败、图片丢失或文字乱码的问题。也可以将有权阅读和导出的网络小说按章节或分卷保存为 EPUB。

## 下载 3.0.0-beta5

| 系统 | 安装包 | 校验 |
| --- | --- | --- |
| Windows 10 / 11 · x64 | [下载安装程序](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta5/KindleEpubFixer-3.0.0-beta5-Setup.exe) | [SHA-256](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta5/KindleEpubFixer-3.0.0-beta5-Setup.exe.sha256) |
| Android 8.0 及以上 · arm64-v8a / x86_64 | [下载签名 APK](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta5/KindleEpubFixer-3.0.0-beta5-Android.apk) | [SHA-256](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta5/KindleEpubFixer-3.0.0-beta5-Android.apk.sha256) |
| 网页版 · Python 3 | [下载便携 ZIP](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta5/KindleEpubFixer-3.0.0-beta5-PWA.zip) | [SHA-256](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta5/KindleEpubFixer-3.0.0-beta5-PWA.zip.sha256) |

这是[预发布版](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/tag/v3.0.0-beta5)。需要稳定版可前往[最新正式版](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/latest)。

- **Windows** 直接运行安装包即可更新。安装目录中的文件会被替换，请将电子书保存在其他目录。
- **Android** 公开签名版 Beta 1 至 Beta 4 可直接覆盖升级。若使用本机调试版，请先将书架中的书另存到应用外，再卸载调试版。卸载会清除应用内的书籍和设置。
- **网页版** 解压后在该目录运行 `python start.py`，浏览器会自动打开本地应用。详见[网页版指南](docs/PWA.md)。

## 修复 EPUB

1. 在 Windows 的「修复 EPUB」页拖入一本或多本书，选择输出目录。在 Android 上可从「修复」页选书，也可以从文件管理器分享 EPUB 到应用。
2. 开始修复。应用会在本机处理目录、封面、图片、字体和排版，尽量保留原书的样式。Android 还可选择「仅修复容器」，只整理 EPUB 的压缩包结构。
3. 在 Windows 的文件详情中打开输出目录，或在 Android 的「书架」中另存、分享。检查修复后的副本，再用 Send to Kindle 发送。

修复详情会列出版式、语言和竖排的识别依据。看到「请核对」时，可对照原书检查文字方向、翻页顺序和语言标签。

**看到「部分完成」时**，打开文件详情查看缺失的章节或资源。Android 会给需要复查的修复结果加上「待检查」标记。请先核对正文和插图，再发送到 Kindle。

## 转制网络小说

在「转制」页选择书源，粘贴作品详情页地址，按提示登录。

三个书源都可预览书名。目录有分卷时，可勾选要导出的卷，核对识别依据、置信度和冲突提示，再按需改名。例如「第2卷 上」和「外传 第2卷」会分别建议为 `02 上` 和 `外传 02`。选择合并可保留分层目录，逐卷导出则每卷生成一本 EPUB。没有可靠分卷时按原站章节顺序导出。

**Windows 使用 Mihomo 时**，如果书源或插图因非公网地址被拦截，可在「设置 → 网络」开启「兼容 Fake IP」后重新转制。该选项默认关闭。开启后允许连接任意 IP，包括本机和内网，请仅转制可信内容。

| 书源 | 可以做什么 |
| --- | --- |
| ESJZone | 选择章节范围，保留插图和章节专用字体。 |
| Masiro | 登录后按章节范围导出，可先查看付费章节的费用。 |
| 轻之国度 | 选择卷、调整卷首封面和简介，合并或逐卷导出。资源帖可查看原帖和下载链接。 |

付费内容需核对数量和总价后确认。报价变化时需重新确认。取消任务无法撤销站点已完成的解锁。

## 离线网页版（试用）

使用便携包或[从源码启动](docs/PWA.md)后，可批量修复 EPUB（每本最大 64 MiB），或用纯文本、封面和插图制书。选择「仅修复容器」可保留正文与样式，整理 EPUB 压缩包。支持逐本预览、下载和打包下载 ZIP。

[网页转制](docs/PWA.md#网页转制)支持粘贴轻之国度、ESJZone 和真白萌的作品或章节网址，选章后生成 EPUB。原站限制跨域或需要登录时，桌面 Chrome、Edge 可使用可选的书源助手。准备好离线资源后，也可断网导入已保存的 HTML 和插图。

关闭页面前，点击「保存草稿」保留正文和图片，或点击「存入书架」保存生成的 EPUB。书架只在当前浏览器和站点可用。换设备或清除站点数据前，在「本地书架」的「备份与恢复」中导出备份 ZIP。备份未加密，请妥善保管。恢复时会跳过相同版本，保留有冲突的两个版本。

[开源许可](LICENSE) · [贡献指南](CONTRIBUTING.md)
