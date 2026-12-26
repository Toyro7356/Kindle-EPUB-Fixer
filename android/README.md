<picture>
  <source media="(prefers-color-scheme: dark)" srcset="art/reader-dark.png">
  <img src="art/reader-light.png" alt="夏日来信" width="104" height="104">
</picture>

# Kindle EPUB Fixer for Android

[3.0.0-beta5 预发布下载](https://github.com/Toyro7356/Kindle-EPUB-Fixer/releases/tag/v3.0.0-beta5) · 版本代码 7 · [更新日志](../CHANGELOG.md)

已安装公开签名版 Beta 1 至 Beta 4 的设备可直接升级到 Beta 5，应用 ID 和签名证书保持不变。无需卸载或清空书架数据。

面向 Android 8.0 及以上的 64 位设备，支持 `arm64-v8a` 和 `x86_64`。应用使用 Kotlin、Jetpack Compose、Material 3 和 Android 17 的 SDK。智能修复直接在设备上运行与桌面共享的 Python 引擎。

## 使用

- **修复** 支持系统选择器批量添加 EPUB，也可以从其他应用打开或分享。智能修复按书籍版式处理结构、目录、脚注、图片和字体。仅修复容器模式会整理 ZIP、清除重复条目及 macOS 元数据，并恢复首项 `mimetype`。两种模式都保留原书。
- **转制** 可输入 HTTPS 详情页或书籍编号，也可以从浏览器分享详情页。ESJZone 支持书名搜索，Masiro 需先登录。三个书源都支持核对原书名、建议名称、识别依据和冲突。目录有分卷时可多选、改名、合并或逐卷导出。轻之国度还支持会话校验、卷首识别、资源帖和原站链接。
- **部分完成** 智能修复后仍有关键校验问题的书会标为「待检查」。转制结果缺章时会显示缺失数量和第一个缺失章节。打开文件详情查看日志，核对正文、图片和目录后再分享。
- **费用** 默认只转制可读内容。付费章节或资源须先查询，再确认费用。改变选择后须重新报价，执行时再次核对数量和金额。取消任务无法撤销站点已经完成的解锁。
- **书架** 支持搜索、打开、另存、多选分享和查看处理日志。设置输出目录后会自动另存一份。卸载会删除应用内副本，重要文件请保存到设备或云端。
- **设置** 可选择跟随系统、浅色或深色。主题色默认跟随系统，Android 12 及以上使用系统动态配色，旧设备使用青绿色。选择「主题色 → 自定义」可调节色相、饱和度和明度，或输入六位十六进制色值。预览满意后点「应用」，浅色和深色主题会分别生成相应配色。可导入授权嵌入的字体，并为作品中的字体名指定替代字体。默认包含朱雀仿宋及其许可。
- **后台和恢复** 通知提供任务状态和取消入口。队列、选项和已完成结果保存在应用私有目录。进程中断后未完成项恢复到等待状态，网页任务和付费操作不会自动重放。

## 图标

![从左至右为彩色原图、叠加校对、浅色线稿和深色线稿](art/portraits.png)

在「设置 → 应用外观 → 应用图标」切换「彩色」和「单色线稿」。两款都使用「夏日来信」原图的取景。启动时会保留系统开屏，短暂等待外观设置恢复。

应用内线稿跟随应用主题色，在「主题色」里可以同时预览浅色和深色效果。查看[五组取色对照](art/ink-palettes.png)。桌面线稿跟随应用的明暗设置。选择「跟随系统」时，Android 12 及以上使用系统动态配色，旧版本使用青绿色。自定义色匹配最接近的内置色系，灰色系使用中性线稿。Android 13 及以上的受支持桌面开启主题图标后，两款图标均由桌面着色。部分桌面会缓存图标，应用被系统暂停时可在下次打开后同步。详见[图标说明](art/README.md)和[首页插图](art/library.svg)。

## 构建

在 Android Studio 中打开 `android/`，或从仓库根目录运行命令。Gradle Wrapper 会下载校验过的 Gradle 发行包。首次构建需要联网下载依赖并编译两个架构的 XML 扩展。

| 工具 | 版本或设置 |
| --- | --- |
| JDK | 17，设置 `JAVA_HOME` |
| Android SDK | `platforms;android-37.2`、`build-tools;36.0.0`、`platform-tools`，设置 `ANDROID_HOME` |
| Android NDK | `29.0.14206865`，支持通过 `ANDROID_NDK_HOME` 指定同版本的独立安装 |
| CMake | SDK 包 `3.31.6`，支持通过 `ANDROID_CMAKE_HOME` 指定带 Ninja 的安装目录 |
| Python | 3.13，设置 `BUILD_PYTHON` 为解释器绝对路径，也可设置 Gradle 属性 `buildPython` |
| 应用配置 | compileSdk 37.2、targetSdk 37、minSdk 26、Chaquopy 17.2.0 |

Windows 可在 PowerShell 中运行以下命令。安装缺少的 SDK 包前，需在 SDK Manager 中安装 Android SDK Command-line Tools (latest)。脚本只设置当前进程的环境变量。

```powershell
.\tools\setup_android.ps1 -InstallMissing
.\tools\build_android.ps1 -Mode Local
```

| 构建模式 | 输出 |
| --- | --- |
| `Debug` | `dist/android/Kindle-EPUB-Fixer-Debug.apk`，开发调试 |
| `Local` | `dist/android/Kindle-EPUB-Fixer-Local.apk`，R8 优化，使用本机调试证书签名，供安装测试 |
| `Release` | `dist/android/Kindle-EPUB-Fixer-Release.apk`，R8 优化，正式发布前需自行签名 |

本机测试包不能覆盖不同签名的安装。请先把书架文件另存到应用外，再卸载调试包。卸载会删除应用内副本和设置。构建脚本会校验 APK 的 ZIP 对齐、内部 ELF 对齐及测试包签名，并生成 `.sha256` 校验文件。

### 发布签名

公开 APK 的签名证书 SHA-256 为 `4d6037f4835c4d323304ba3bce449102d8e4766dc61638aa67d1474a5c777bbc`。使用 Android SDK 的 `apksigner verify --verbose --print-certs` 核对，文件摘要则与发行页的 `.sha256` 对照。

维护者在原 Windows 用户下，用 PowerShell 7.2+ 从仓库根目录执行以下命令。公开附件使用签名后的版本化 APK 与校验文件。

```powershell
.\tools\build_android.ps1 -Mode Release
.\tools\sign_android.ps1
```

独立发行者首次创建自己的签名时才使用 `-Initialize`。请保管好仓库外的 PKCS#12 密钥及其密码，密码使用 Windows DPAPI 保护。更换机器或重装系统前，务必在受保护的离线环境验证备份可恢复。仅复制 DPAPI 文件到另一账户无法解密。切勿将私钥、密码或加密凭据提交到仓库。

在 Windows 端用 PowerShell 7.2 或更高版本检查备份。按提示输入单独保存的密码，脚本会匹配发布证书指纹并测试私钥签名。恢复到新 Windows 账户时，先执行仅验证命令，确认成功后再去掉 `-VerifyOnly`。脚本拒绝覆盖已有签名配置。自行发行的分支应使用独立核验过的证书 SHA-256 作为 `-CertificateSha256` 参数。

```powershell
.\tools\restore_android_signing.ps1 -KeyStore 'D:\Backup\android-release.p12' -VerifyOnly
```

其他系统使用 Gradle Wrapper。下列命令均在仓库根目录执行。

```sh
./android/gradlew -p android --warning-mode=all :app:testDebugUnitTest :app:lintDebug :app:lintRelease :app:assembleDebug :app:assembleRelease
python3.13 android/native/check_apk.py android/app/build/outputs/apk/release/app-release-unsigned.apk
```

## 测试与实现

- 在安装了项目 Python 依赖的虚拟环境中执行 `python -W error -m unittest discover -s tests`。书源测试使用本地样例，覆盖选卷、普通章节、费用复核和取消。
- 将 `ANDROID_SERIAL` 设为自己的测试模拟器，运行 `./android/gradlew -p android :app:connectedDebugAndroidTest`。建议分别使用普通 Android 17 与 Google APIs 16 KB 镜像，调用 `adb shell getconf PAGE_SIZE` 核对内存页大小。
- `native/build_xml.py` 校验源码和 Python 目标包的哈希，使用 NDK 为两个 ABI 编译 lxml、libxml2 和 libxslt。构建产物保留上游许可。检查脚本覆盖 APK 下的原生库和 Chaquopy 嵌套归档。
- 图片处理通过 Android 系统编解码器完成。导入文件、转换和写入均在后台执行，单本输入上限为 2 GiB。书源可用性取决于站点状态、登录权限和网络环境，请仅处理有权使用的内容。
