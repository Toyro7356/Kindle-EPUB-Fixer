<picture>
  <source media="(prefers-color-scheme: dark)" srcset="android/art/reader-dark.png">
  <img src="android/art/reader-light.png" alt="Kindle EPUB Fixer" width="112" height="112">
</picture>

# Kindle EPUB Fixer

**简体中文** · [English](README.en.md) · [更新日志](CHANGELOG.md) · [反馈问题](https://github.com/Toyro7356/Kindle-EPUB-Fixer/issues)

修复 EPUB 中可能导致 Send to Kindle 发送失败、图片丢失或文字乱码的问题。也可以将有权阅读和导出的网络小说按章节或分卷保存为 EPUB。

## 下载 3.0.0-beta4

| 系统 | 安装包 | 校验 |
| --- | --- | --- |
| Windows 10 / 11 · x64 | [下载安装程序](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta4/KindleEpubFixer-3.0.0-beta4-Setup.exe) | [SHA-256](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta4/KindleEpubFixer-3.0.0-beta4-Setup.exe.sha256) |
| Android 8.0 及以上 · arm64-v8a / x86_64 | [下载签名 APK](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta4/KindleEpubFixer-3.0.0-beta4-Android.apk) | [SHA-256](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta4/KindleEpubFixer-3.0.0-beta4-Android.apk.sha256) |

这是[预发布版](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/tag/v3.0.0-beta4)。需要稳定版可前往[最新正式版](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/latest)。

- **Windows** 直接运行安装包即可更新。安装目录中的文件会被替换，请将电子书保存在其他目录。
- **Android** 公开签名版 Beta 1 至 Beta 3 可直接覆盖升级。若使用本机调试版，请先将书架中的书另存到应用外，再卸载调试版。卸载会清除应用内的书籍和设置。

## 修复 EPUB

1. 在 Windows 的「修复 EPUB」页拖入一本或多本书，选择输出目录。在 Android 上可从「修复」页选书，也可以从文件管理器分享 EPUB 到应用。
2. 开始修复。应用会在本机处理目录、封面、图片、字体和排版，尽量保留原书的样式。Android 还可选择「仅修复容器」，只整理 EPUB 的压缩包结构。
3. 在 Windows 的文件详情中打开输出目录，或在 Android 的「书架」中另存、分享。检查修复后的副本，再用 Send to Kindle 发送。

**看到「部分完成」时**，打开文件详情查看缺失的章节或资源。Android 会给需要复查的修复结果加上「待检查」标记。请先核对正文和插图，再发送到 Kindle。

## 转制网络小说

在「转制」页选择书源，粘贴作品详情页地址，按提示登录。

**Windows 使用 Mihomo 时**，如果书源或插图因非公网地址被拦截，可在「设置 → 网络」开启「兼容 Fake IP」后重新转制。该选项默认关闭。开启后允许连接任意 IP，包括本机和内网，请仅转制可信内容。

| 书源 | 可以做什么 |
| --- | --- |
| ESJZone | 选择章节范围，保留插图和章节专用字体。 |
| Masiro | 登录后按章节范围导出，可先查看付费章节的费用。 |
| 轻之国度 | 选择卷、调整卷首封面和简介，合并或逐卷导出。资源帖可查看原帖和下载链接。 |

付费内容需核对数量和总价后确认。报价变化时需重新确认。取消任务无法撤销站点已完成的解锁。

## 离线网页版（试用）

可从源码[在本机运行网页版](docs/PWA.md)，修复单本 EPUB（最大 64 MiB），或用纯文本、封面和插图制书。准备离线资源后可断网使用，文件留在浏览器中处理。关闭页面前请下载结果。网页端暂不支持网络书源。

[开源许可](LICENSE) · [贡献指南](CONTRIBUTING.md)
