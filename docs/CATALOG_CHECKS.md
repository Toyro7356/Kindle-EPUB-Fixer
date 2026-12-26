# 书源、命名和识别的三端验收

书源适配器、共享引擎或客户端选卷逻辑变更后，先用相同的离线样例检查 Windows、Android 和网页版，再分别检查打包后的应用。测试使用生成的正文和模拟的书源响应，无需真实账号或购买。

## 验收口径

| 项目 | 需要核对的行为 | 自动化用例 |
| --- | --- | --- |
| 三个书源共用目录 | 轻之国度保留站点卷 ID，ESJZone 读取作品内的分组，真白萌保留父子关系。混合目录的散章留在顶层，父级缺失或成环时仍能按原顺序导出。报价和导出使用相同选区，过期卷 ID 应报错。 | [目录与范围](../tests/test_novel_catalog.py)、[卷首与分卷](../tests/test_lightnovel_source.py)、[中断与部分结果](../tests/test_volume_stream.py) |
| 三端命名一致 | 比较原书名、建议、手填结果和卷顺序。打开产物核对文件名、OPF 的书名、NAV 和 NCX 的文字及层次。保留同名不同父卷，完整名称相同时按顺序消歧。 | [命名规则](../tests/test_novel_naming.py)、[跨端产物](../tests/test_catalog_clients.py) |
| 识别依据和冲突 | 书名和卷名可查看依据、置信度和冲突。检查完结与连载并存、孤立数字、重名和缺少分组的回退。完整修复还需说明版式、语言及适用的阅读方向判断，避免把正文片段写入诊断。 | [目录证据](../tests/test_novel_catalog.py)、[书籍分析](../tests/test_book_analysis.py)、[后端事件](../tests/test_backend_events.py) |

## 同一组样例

三站分别使用书名 `【完结】山谷` 以及四个同名为「序章」的章节。每章归属不同的卷。

| 书源卷名 | 建议卷名 | 导出时使用 |
| --- | --- | --- |
| 第2卷 上 | 02 上 | 02 上 |
| 第2卷 下 | 02 下 | 02 下 台版 |
| 外传 第2卷 | 外传 02 | 外传 02 |
| 第4～第6卷 合集 | 04–06 合集 | 04–06 合集 |

建议书名应为 `山谷`。将书名手动改成 `【完结】手动书名`，修改第二卷并逆序选择。目录仍按来源排序。合并后书名保留手填的状态标记，各卷下均有一个「序章」。分卷时第二本应为 `【完结】手动书名 02 下 台版.epub`，目录只有「序章」。

[跨端产物测试](../tests/test_catalog_clients.py) 调用桌面命令行、Android Python 桥接和浏览器 Python 引擎。每个书源在每个入口生成一本合并书和四本分卷书，共核对 45 本 EPUB。它还检查了文件名清理后的碰撞、超长书名和草稿层级。

## 复测步骤

1. 在仓库根目录安装依赖后执行 `python -W error tools/check_offline.py`。只核对三端样例时可执行 `python -m unittest discover -s tests -p test_catalog_clients.py -v`。
2. Windows 执行 `dotnet run --project tools/BackendChecks/BackendChecks.csproj -c Release`，再用 WinUI 检查全选、清空、重名提示、改名预览、章节范围及导出文件。
3. Android 按[设备测试说明](../android/README.md#测试与实现)运行单元测试和设备测试。核对嵌入引擎的目录层级、手填名称、识别提示及选区变更后重新报价。
4. 网页版按[浏览器验收](PWA.md#可重复验收)运行 `web` 和 `helper`。用 `python tools/pwa/check_catalog.py` 核对合并、重开草稿和拆分下载的文件。

离线用例用于验证固定输入的结果。站点改版、真实账号权限、手机浏览器内存限制及 Kindle 最终显示效果需要单独验证。
