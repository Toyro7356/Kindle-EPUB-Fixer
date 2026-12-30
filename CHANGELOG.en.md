# Changelog

[简体中文](CHANGELOG.md) · **English** · [Downloads and usage](README.en.md) · [All releases](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases)

## [3.0.0] - 2026-12-30

### Changes since 2.3.0

- **Android and offline web apps.** Android adds batch repair, web novel conversion, font imports and a local bookshelf. The web app supports offline HTML imports, chapter previews, batch repair and bookshelf backups. Extract the portable ZIP and run `python start.py`.
- **Vertical Traditional Chinese novels.** The engine checks the styles used by reflowable body text and excludes fixed illustrations and navigation. Eligible books keep vertical text and right-to-left page turns. When needed, the engine adds a Kindle direction hint without overriding existing declarations. Repair details explain the decision. The CLI accepts `--direction-mode` with `auto`, `preserve` or `horizontal`.
- **Fonts and images.** The engine checks glyph tables to fix mislabeled TTF and OTF files and their CSS references while preserving publisher fonts. It registers existing images missing from the manifest and removes broken links in unused backgrounds and image-only cover stylesheets. Missing chapters or body resources are flagged for review.
- **Volume exports.** LightNovel, ESJZone and Masiro share title, volume numbering and navigation rules. Review and rename volumes before combining or exporting them individually. The app writes one volume at a time and asks for confirmation again if a purchase count or total changes. The web app does not support purchases.
- **Windows improvements.** Better display scaling, startup and window restoration. Cancelling extraction during an upgrade keeps the previous version available. The optional Fake IP setting for proxies such as Mihomo allows connections to local and private addresses. It is off by default. Use it only with trusted sources.

### Downloads and upgrades

- [Windows x64](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0/KindleEpubFixer-3.0.0-Setup.exe) · [Signed APK for Android 8.0+](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0/KindleEpubFixer-3.0.0-Android.apk) · [Portable web app](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0/KindleEpubFixer-3.0.0-PWA.zip)
- Android uses the existing certificate and can update 3.0.0 betas signed with that certificate in place. The Windows installer has no Authenticode signature. Verify your download against the matching `.sha256` file.
- Check a repaired copy on your Kindle. Kindle Previewer and personal documents delivered through Send to Kindle can render differently.

## [3.0.0-beta5] - 2026-12-26

- LightNovel.fun, ESJZone and Masiro share one catalog format. Edit book and volume names, merge volumes in source order or export them separately. Merged books retain parent folders. Chapters stay in a flat list when the source has no reliable groups.
- Windows, Android and the web app now use the same naming rules. Suggestions retain parts, side stories, editions and volume ranges. Review the evidence, confidence and conflicts before export. Manual names take precedence.
- EPUB repair checks layout declarations, text, images and active vertical styles. It preserves language tags and reading direction when the evidence is mixed or inconclusive. Task details explain the decision.
- LightNovel.fun is less likely to treat a regular first chapter as front matter. A synopsis alone no longer displaces an existing site cover.
- Extract the [portable web app](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/download/v3.0.0-beta5/KindleEpubFixer-3.0.0-beta5-PWA.zip) and run `python start.py` with Python 3. The app supports web novels, offline HTML import, batch repairs, chapter previews and bookshelf backups. It never buys or unlocks chapters.
- Android uses the same signing certificate. Install directly over any public build from Beta 1 through Beta 4.

## [3.0.0-beta4] - 2026-12-21

- Windows adds a Fake IP option under Settings → Network for Mihomo and similar proxies. It supports illustrations from any image host, cross-domain redirects, and custom IP ranges.
- The option is off by default. Enabling it allows HTTPS requests to local and private addresses, so use it only with trusted content. The app still verifies certificates and keeps source cookies off third-party image hosts.
- The Windows theme picker, Fake IP switch, and font import button now share the same right edge. When the app blocks a non-public address, the message points to the new setting.

## [3.0.0-beta3] - 2026-12-20

- Windows and Android now flag partial results and explain which chapters or essential resources are missing. Android marks repaired copies that need review in the bookshelf.
- Export checks now cover empty chapters, reading order, and missing image or font references. Exporting one volume at a time reduces memory use and keeps unfinished files out of the results.
- Windows starts repair jobs faster on small books. Cancelling an update during extraction leaves the previous version usable.
- Masiro and LightNovel.fun recheck the number of paid items and the total cost before purchase. A change to either requires fresh confirmation.
- A new offline web app runs from source. Repair one EPUB at a time or create a book from text, a cover, and illustrations in your browser. Online novel sources still require a native app.

## [3.0.0-beta2] - 2026-12-18

- Android added color and line-art icons, theme previews, and custom colors. Switching icons keeps the current screen open.
- Windows improved installer text on high-resolution displays, restored window position and size, and fixed startup flicker and shifting content during sidebar animation. The accent color follows Windows.
- Fixed broken image, stylesheet, font, and SVG cover references when the intended file is clear. Repaired damaged XML declarations while preserving ambiguous links and unrelated interactive scripts.

## [3.0.0-beta1] - 2026-12-17

- The first Android release brought batch EPUB repair, web novel conversion, font imports, and a searchable bookshelf to 64-bit phones and tablets. Books can be saved or shared from the shelf.
- Updated the Windows app and installer icons. Window icons follow the light or dark theme.
- Improved archive checks and removed active scripts from converted chapters. Long export names now leave room for file extensions and numbering to prevent collisions.

## [2.3.0] - 2026-12-10

- LightNovel.fun now detects front matter in each volume’s first chapter and extracts a cover and synopsis. Missing details fall back to the site’s metadata.
- Review or override detection for each volume, select all volumes, or clear the selection. Merged books use the first exported cover and list synopses by volume.

## [2.3.0-beta1] - 2026-12-08

- Added LightNovel.fun sign-in and volume selection. Export separate EPUBs or merge them into a book with a nested table of contents.
- Resource posts show the original links and downloads. Review costs and available balance before unlocking chapters or resources.

## [2.2.0] - 2026-11-29

- Windows added drag and drop, batch repair, cancellation, and output folder selection. File details now offer copyable logs and a folder shortcut. Improved wide layouts and dark mode.
- ESJZone and Masiro remember separate URLs, chapter ranges, and sessions. Improved retry delays and custom font rendering, and added cover pages and author and translator credits.

## [2.2.0-beta1] - 2026-07-29

- Added Masiro sign-in and conversion with legacy chapter lists, chapter ranges, and illustrations. Purchases are off by default and require a cost preview and confirmation.
- Fixed premature closure of the sign-in window and reduced rate limits during consecutive chapter requests.

## [2.1.0-beta2] - 2026-06-23

- Slow chapters retry separately while other downloads continue. Chapters that still fail are skipped and logged.
- Improved log scrolling and responsiveness during long conversions. Command-line users can adjust concurrency, timeouts, and retries.

## [2.1.0-beta1] - 2026-06-22

- Fixed garbled text in Kindle and Calibre by embedding ESJZone’s custom fonts only in chapters that need them.

## [2.0.1] - 2026-05-10

- Fixed invalid markup and characters that caused EPUB validation errors. Failed image downloads no longer leave broken remote links.

## [2.0.0] - 2026-05-10

- Windows added ESJZone sign-in, chapter selection, and EPUB export with an output folder picker, progress, and logs.
- Fixed duplicate contents entries, author credits, spacing, and missing illustrations. WebP and animated images become static JPEGs for Kindle compatibility.

## [2.0.0-beta.1] - 2026-05-10

- First public preview of ESJZone export to EPUB.

## [1.4.0] - 2026-05-08

- Fixed invalid Windows paths, conflicting resource names, missing images after WebP conversion, and false DRM warnings from obsolete metadata.
- Added broken font checks and improved missing font replacement and the Zhuque Fangsong fallback.

## [1.4.0-beta.1 - 1.4.0-beta.3] - 2026-04-28 – 2026-05-07

- Introduced the Windows installer and a new desktop app with batch tasks, per-book logs, font discovery, and settings.

## [1.3.x] - 2026-04

- Adapted repairs to each book’s layout to preserve comics, SVG pages, and footnotes. Improved text decoding, language metadata, and file names.

## [1.1.0] - 2026-04-15

- Added language corrections, comic metadata cleanup, and output validation.

## [1.0.0] - 2026-04-15

- First release of EPUB repair for Kindle.
