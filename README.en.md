<picture>
  <source media="(prefers-color-scheme: dark)" srcset="android/art/reader-dark.png">
  <img src="android/art/reader-light.png" alt="Kindle EPUB Fixer" width="112" height="112">
</picture>

# Kindle EPUB Fixer

[简体中文](README.md) · **English** · [Changelog](CHANGELOG.en.md) · [Report an issue](https://github.com/Toyro7356/Kindle-EPUB-Fixer/issues)

Repair EPUBs that fail to send through Send to Kindle, lose images, or display garbled text. You can also save web novels as EPUBs by chapter or volume when you have permission to read and export them.

## Download 3.0.0-beta4

| System | Download | Checksum |
| --- | --- | --- |
| Windows 10 / 11 · x64 | [Windows installer](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta4/KindleEpubFixer-3.0.0-beta4-Setup.exe) | [SHA-256](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta4/KindleEpubFixer-3.0.0-beta4-Setup.exe.sha256) |
| Android 8.0 or later · arm64-v8a / x86_64 | [Signed APK](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta4/KindleEpubFixer-3.0.0-beta4-Android.apk) | [SHA-256](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta4/KindleEpubFixer-3.0.0-beta4-Android.apk.sha256) |

This is a [prerelease](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/tag/v3.0.0-beta4). You can also download the [latest stable release](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/latest).

- **Windows** — Run the installer to update. Keep books outside the installation folder because the installer replaces its contents.
- **Android** — Install directly over the public Beta 1, Beta 2, or Beta 3 APK. If you used a local debug build, save your books outside the app before uninstalling it. Uninstalling removes the app’s private copies and settings.

## Repair an EPUB

1. On Windows, drag one or more books onto the repair page and choose an output folder. On Android, select books in the app or share them from your file manager.
2. Start the repair. The app checks navigation, covers, images, fonts, and layout on your device while preserving the original styling where possible. Android also offers a container-only mode that fixes the ZIP structure.
3. On Windows, open the output folder from the file details. On Android, save or share a copy from the bookshelf. Check the result before sending it through Send to Kindle.

**If a task finishes partially**, open its details to check for missing chapters or resources. Android marks repaired files that need review with “待检查”. Check the text and illustrations before sending the book.

## Convert a web novel

On the conversion page, select a source, paste a book’s detail page URL, and sign in if prompted.

**Using Mihomo on Windows?** If a source or illustration is blocked because it resolves to a non-public address, turn on “兼容 Fake IP” under “设置 → 网络” and retry. This option is off by default. It allows connections to any IP, including local and private addresses, so use it only with trusted content.

| Source | Options |
| --- | --- |
| ESJZone | Select a chapter range and include illustrations and chapter-specific fonts. |
| Masiro | Sign in, select chapters, and preview the cost of paid chapters. |
| LightNovel.fun | Select volumes, adjust cover and synopsis detection, and export a single book or one file per volume. Resource posts include links to the original post and downloads. |

Review the item count and total cost before confirming a purchase. If the quote changes, confirm the new quote. Cancelling a task cannot reverse purchases already completed on the site.

## Offline web app (preview)

You can run the web app locally from source to repair one EPUB at a time or create a book from text, a cover, and illustrations. Once the offline files are ready, it works without a connection. Books stay in your browser. Download your results before closing the page. Online novel sources require the Windows or Android app.

<details>
<summary>Run the web app locally</summary>

With Python and the [project dependencies](requirements.txt) installed, run these commands from the repository root.

```sh
python tools/build_pwa.py --download
python -m http.server 8010 --bind 127.0.0.1 --directory build/pwa
```

Open [the local web app](http://127.0.0.1:8010/). Select “准备离线使用” and wait for “离线就绪” before disconnecting. The input limit for EPUB repair is 64 MiB.

</details>

[License](LICENSE) · [Contributing](CONTRIBUTING.md)
