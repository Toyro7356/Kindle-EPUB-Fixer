# 图标资源

默认图标为「夏日来信」。Android 启动器的五款彩色图标可在设置中切换，系统单色图标共用一张阅读头像矢量图。普通应用构建直接使用已导出的资源。

| 样式 | 资源目录 |
| --- | --- |
| 夏日来信（默认） | `smile` |
| 薄荷书页 | `aqua` |
| 樱夜物语 | `sakura` |
| 星夜银蓝 | `midnight` |
| 栗色书签 | `berry` |

## 跨平台使用

仓库内 `smile/original.png` 是移除元数据后的 1254 × 1254 原画。`smile/alpha.png` 是同尺寸灰度蒙版，白色保留人物和书本，黑色替换背景。2048 像素档由原画重采样。其他四款在独立素材包中保留 2048 像素底图。

Android 为浅色和深色分别导出前景与背景。默认图标的彩色层不预裁圆角，启动器自行选择形状。Windows 的 `app.ico` 和 `app-dark.ico` 各含 16 至 256 像素的 20 个图像。小图使用 32 位位图并对人脸单独取景，大图使用 PNG。标题栏使用对应的 64 像素透明 PNG。

`light/` 和 `dark/` 各含 26 档透明圆角 PNG，边长依次为 16、20、24、28、32、36、40、44、48、60、64、72、80、96、128、144、150、180、192、256、310、384、512、768、1024 和 2048 像素。需要自行裁切时使用 `square-2048.png`。每个主题的 `adaptive/` 下提供 432 像素的 `face.png` 和 `back.png`，画布对应 108 dp，预留启动器蒙版和动效边距。单色矢量文件为 `ic_launcher_mono.xml`。

根目录 GitHub README 的用法示例，可将两张预览图替换为所选款式对应主题的 `reader-256.png`。

```html
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="android/art/reader-dark.png">
  <img src="android/art/reader-light.png" width="112" height="112" alt="Kindle EPUB Fixer">
</picture>
```

## 本地重新导出

在仓库根目录运行以下命令，生成默认图标的多尺寸素材，并同步 Android、Windows 和两个 README 的资源。使用 `--input` 指定解压后的五款素材目录可重新导出全部款式，单独更新某款可再加 `--design aqua`。

```powershell
python -m pip install Pillow resvg-py
python tools/export_icons.py --android --desktop
```
