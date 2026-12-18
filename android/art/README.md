# 图标资源

![彩色原图、线稿叠加校对、浅色线稿和深色线稿](portraits.png)

从左至右为彩色、叠图校对、浅底线稿和深底线稿。应用只提供彩色和单色线稿两种选项。

## Android

彩色图标使用「夏日来信」。`smile/original.png` 是 1254 × 1254 原画，`smile/alpha.png` 是同尺寸的前景蒙版。导出工具对浅色、深色各生成一套人物、背景和应用内头像。

两张 576 × 576 的透明蒙版放在 `app/src/main/res/drawable-nodpi/`。浅色版 `reader_ink.png` 的不透明区域表示线条。深色版 `reader_ink_night.png` 用透明度表示受光强度，让瞳孔、睫毛和轮廓保持深色。应用内按明暗模式选择蒙版，使用当前 Material 3 主题色着色。深色模式以头发和脸颊为取色参考，头发保留主题色，脸颊使用同色系的浅色。`nightInkFilter` 只调整 RGB，保留原始透明度和线宽。

![五种自定义主题色在浅色和深色模式下的应用内线稿](ink-palettes.png)

桌面图标的 108 dp 画布中央放置 72 dp 的画面。彩色资源在四边各延展 18 dp，线稿通过 XML 的 16.67% 留白匹配这一取景。Gradle 的 `LauncherIcons` 为系统色、12 个色相和中性色分别生成独立的浅色、深色自适应图标。应用切换主题或收到系统配置变化时只更新发生变化的桌面入口。`ic_launcher_mono.xml` 通过 `launcher_ink_mask` 选择明暗蒙版，系统主题图标由桌面着色。设备测试覆盖取景、眼睛明暗和入口切换。

## Windows

`app.ico` 和 `app-dark.ico` 各含 16 至 256 像素的 20 档图像。小图使用 32 位位图并对人脸单独取景，大图使用 PNG。标题栏使用 64 像素透明 PNG。安装器会复制一份带内容哈希的图标，供快捷方式和卸载列表使用。

## 重新导出

在仓库根目录执行下列命令，可重新生成彩色资源、Windows 图标和 README 头像。线稿为独立的透明图层，不会被覆盖。

```powershell
python -m pip install Pillow resvg-py
python tools/export_icons.py --android --desktop
```
