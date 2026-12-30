<picture>
  <source media="(prefers-color-scheme: dark)" srcset="android/art/reader-dark.png">
  <img src="android/art/reader-light.png" alt="Kindle EPUB Fixer" width="112" height="112">
</picture>

# Kindle EPUB Fixer

[简体中文](README.md) · **English** · [Changelog](CHANGELOG.en.md) · [Report an issue](https://github.com/Toyro7356/Kindle-EPUB-Fixer/issues)

Repair EPUBs that fail to send through Send to Kindle, lose images, or display garbled text. You can also save web novels as EPUBs by chapter or volume when you have permission to read and export them.

## Download 3.0.0

| System | Download | Checksum |
| --- | --- | --- |
| Windows 10 / 11 · x64 | [Windows installer](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0/KindleEpubFixer-3.0.0-Setup.exe) | [SHA-256](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0/KindleEpubFixer-3.0.0-Setup.exe.sha256) |
| Android 8.0 or later · arm64-v8a / x86_64 | [Signed APK](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0/KindleEpubFixer-3.0.0-Android.apk) | [SHA-256](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0/KindleEpubFixer-3.0.0-Android.apk.sha256) |
| Web app · Python 3 | [Portable ZIP](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0/KindleEpubFixer-3.0.0-PWA.zip) | [SHA-256](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0/KindleEpubFixer-3.0.0-PWA.zip.sha256) |

[Release notes](CHANGELOG.en.md) · [All 3.0.0 downloads](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/tag/v3.0.0)

- **Windows** — Run the installer to update. Keep books outside the installation folder because the installer replaces its contents.
- **Android** — Install over a 3.0.0 beta signed with the same certificate. If you used a local debug build, save your books outside the app before uninstalling it. Uninstalling removes the app’s private copies and settings.
- **Web app** — Extract the ZIP and run `python start.py` in that folder. The launcher opens the local app in your browser.

## Repair an EPUB

1. On Windows, drag one or more books onto the repair page and choose an output folder. On Android, select books in the app or share them from your file manager.
2. Start the repair. The app checks navigation, covers, images, fonts, and layout on your device while preserving the original styling where possible. Android also offers a container-only mode that fixes the ZIP structure.
3. On Windows, open the output folder from the file details. On Android, save or share a copy from the bookshelf. Check the result before sending it through Send to Kindle.

Task details explain how the engine identified the layout, language and any vertical text. Review conflicting evidence before sending the book.

For eligible vertical Traditional Chinese novels, the app preserves right-to-left page turns. The engine also corrects mislabeled TTF and OTF files. Kindle may show a Publisher Font option when the book includes embedded fonts. See [the repair process](docs/PROCESS_FLOW.md) for details.

**If a task finishes partially**, open its details to check for missing chapters or resources. Android marks repaired files that need review with “待检查”. Check the text and illustrations before sending the book.

## Convert a web novel

On the conversion page, select a source, paste a book’s detail page URL, and sign in if prompted.

When the source groups chapters by volume, check the suggested book and volume names before exporting. For example, `第2卷 上` and `外传 第2卷` become `02 上` and `外传 02`. Edit the suggestions to keep a preferred spelling. Merge the selection to keep a nested table of contents, or export one EPUB per volume. Without clear groups, the app keeps the original chapter order.

**Using Mihomo on Windows?** If a source or illustration is blocked because it resolves to a non-public address, turn on “兼容 Fake IP” under “设置 → 网络” and retry. This option is off by default. It allows connections to any IP, including local and private addresses, so use it only with trusted content.

| Source | Options |
| --- | --- |
| ESJZone | Select a chapter range and include illustrations and chapter-specific fonts. |
| Masiro | Sign in, select chapters, and preview the cost of paid chapters. |
| LightNovel.fun | Select volumes, adjust cover and synopsis detection, and export a single book or one file per volume. Resource posts include links to the original post and downloads. |

Review the item count and total cost before confirming a purchase. If the quote changes, confirm the new quote. Cancelling a task cannot reverse purchases already completed on the site.

## Offline web app (preview)

Run the web app locally to repair multiple EPUBs in sequence or create a book from text, a cover, and illustrations. Choose “仅修复容器” to rebuild just the container while preserving the book’s content and styles. Preview chapters, download individual copies or get a ZIP of all available results.

Use [网页转制](docs/PWA.md#网页转制) to select chapters from LightNovel.fun, ESJZone and Masiro book or chapter links. The optional desktop Chrome and Edge extension can help when a site restricts cross-origin requests or requires a browser session. Once the offline files are ready, you can also import saved HTML and illustrations without a connection.

Before closing the page, select “保存草稿” to keep a draft with its images or “存入书架” to save the generated EPUBs. The local library is specific to this browser and site. Before switching devices or clearing site data, open “本地书架” and use “备份与恢复” to export a backup ZIP. Keep it private as the archive is unencrypted. Restoring a backup skips matching revisions and keeps both copies of conflicting drafts.

<details>
<summary>Run the web app locally</summary>

With Python and the [project dependencies](requirements.txt) installed, run this command from the repository root.

```sh
python tools/build_pwa.py --download --serve
```

The [local web app](http://127.0.0.1:8010/) opens automatically. Select “准备离线使用” and wait for “离线就绪” before disconnecting. The input limit for EPUB repair is 64 MiB. To build a portable copy, replace `--serve` with `--bundle dist/KindleEpubFixer-PWA.zip`. Extract the ZIP and run `python start.py` with Python 3. The launcher uses only the standard library.

</details>

[License](LICENSE) · [Contributing](CONTRIBUTING.md)
