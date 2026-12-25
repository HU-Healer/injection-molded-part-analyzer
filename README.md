# 注塑零件分析工具

打开 STEP，在三维模型上量尺寸、找筋位和 BOSS 柱，检查开模前需要复核的结构。

**[下载 Windows x64 安装程序 · 0.3.34 预览版](https://github.com/HU-Healer/injection-molded-part-analyzer/releases/download/v0.3.34-preview/InjectionPartAnalyzer-0.3.34-preview-x64-Setup.exe)**　·　[使用说明](docs/11-使用说明.md)　·　[历史发行](https://github.com/HU-Healer/injection-molded-part-analyzer/releases)

下载 `Setup.exe`，双击后可选择安装文件夹，并可选择在桌面创建快捷方式。升级时安装程序会沿用上次的目录，无需为版本号新建文件夹。无需解压或另装 Python。

安装包约 63 MB。本机 NTFS 覆盖安装后约占 97 MB，安装时需先展开约 302 MB。不支持透明压缩的卷会保留展开大小。缓存和运行内存另计。

适用 Intel / AMD 64 位 Windows 10、11。32 位 Windows 不支持。Windows 11 ARM64 的 x64 模拟运行尚未验证。

## 新对话从哪里接手？

先读 [对话交接](CODEX_CONTEXT.md) 和 [开发约定](AGENTS.md)，再按任务查 [进度与实测](docs/09-开发进度.md)、[恢复版本](docs/10-版本与恢复指南.md) 或 [设计规则依据](docs/02-设计依据与计算规则.md)。

- **已完成**　STEP 看图、测量与剖切、结构初检、拔模检查、材料选择、项目保存和报告导出。
- **优先改进**　漏掉的筋位、隔板和带孔结构误判、大模型速度、不同电脑上的安装验证。候选和拔模风险仍需工程师确认。
- **后续规划**　大模型 API 和本地部署、装配干涉、模具设计、注塑仿真与成本优化。

## 功能怎么实现？

| 想改什么 | 实现方法与代码入口 |
|---|---|
| 打开模型 | [轻量首页](scripts/FileWindow.cs) 选文件后启动 [三维工作台](src/ima/ui)，[导入进程](src/ima/import_worker.py) 用 Open CASCADE 读取 STEP，按需分析。 |
| 测量与剖切 | [看图工具](src/ima/ui/view_tools) 选取点、线、面。[截面计算](src/ima/cad/section_measure.py) 求实体和平面的交线，再量两条边的最短距离。 |
| 看筋位和柱壁 | [特征识别](src/ima/features) 找几何候选，结合壁厚采样和 [规则](src/ima/rules) 给出建议，在模型上定位并人工确认。 |
| 查卡扣 | [装配初筛](src/ima/features/assembly_snaps.py) 匹配两个独立实体，查看扣合量、宽度和退扣倾向。单件可直接[试算](src/ima/ui/snap_trial.py)。 |
| 查拔模、选材料 | 从直边确定开模方向，结合面法向和遮挡采样标出风险。[材料](src/ima/materials) 与 [受力计算](src/ima/calculations) 按实体设置。 |
| 保存和分享 | [存储](src/ima/storage) 保存项目数据，[报告](src/ima/reports) 导出 HTML 和 JSON。 |

## 仓库里的文件做什么？

| 文件或目录 | 用途 |
|---|---|
| [README.md](README.md) · [CODEX_CONTEXT.md](CODEX_CONTEXT.md) · [AGENTS.md](AGENTS.md) | 本页导航、对话记录与待办、每轮开发和发行要求。 |
| [src/ima](src/ima) · [tests](tests) · [docs](docs) | 软件源码、自动化测试、设计与历史记录。 |
| [scripts](scripts) | [准备开发环境](scripts/install.ps1)、[运行](scripts/run.ps1)、[构建](scripts/build.ps1)、[制作安装包](scripts/windows.iss)、[验证](scripts/verify-package.ps1)。 |
| [打包依赖](scripts/hooks/hook-OCP.py) · [运行库清单](scripts/runtime_files.py) · [缓存管理](src/ima/storage/cache_policy.py) | 选择 CAD 必需库、生成安装和升级清单、控制工作台的临时文件与项目源缓存。 |
| [pyproject.toml](pyproject.toml) · [requirements-lock.txt](requirements-lock.txt) | 软件版本和项目配置、构建时使用的依赖版本。 |
| [injection_analyzer.spec](injection_analyzer.spec) · [third_party](third_party) · [.gitignore](.gitignore) | PyInstaller 打包配置、第三方资料、排除本地文件的规则。 |

## 0.3 和 0.3.5 是什么？

`0.3` 是版本系列，`0.3.5` 是其中一次更新，`preview` 表示预览版。文档名前的 `15`、`27` 等是文档编号。直接使用软件只需下载页首安装程序。

| 版本与记录 | 主要变化 |
|---|---|
| [0.3.34](docs/qa/0.3.34-test-report.md) | 补齐开口边缘同排短筋，分开高亮共用端面和圆角。 |
| [0.3.33](docs/qa/0.3.33-test-report.md) | 识别带拔模斜度的筋和交叉筋，区分隔板、外壁与开放槽。 |
| [0.3.32](docs/qa/0.3.32-test-report.md) | 优先显示平行孔中心距，修复检查入口和剖切退出，自动预填卡扣试算。 |
| [0.3.31](docs/qa/0.3.31-test-report.md) | 加快斜切封口与连续切换剖位时的精确校验。 |
| [0.3.30](docs/qa/0.3.30-test-report.md) | 修复从旧版升级时部分运行库残留的问题。 |
| [0.3.29](docs/qa/0.3.29-test-report.md) | 剖切实时预览，独立进程并行求交，精简 CAD 运行库并加强安装压缩。 |
| [0.3.28](docs/qa/0.3.28-test-report.md) | 告警实体剖切封口可开关，退出卡扣剖面恢复选择和外观。含覆盖安装对照截图。 |
| [0.3.27](docs/qa/0.3.27-test-report.md) | 壳体闭合截面填充、卡扣剖面残线和小窗口布局修复，升级同步更新私有运行库。 |
| [0.3.26](tests/test_audit_0326.py) | 精简安装包，自动清理旧缓存，修复卡扣视图冲突、配置迁移和步骤高亮。 |
| [0.3.25](tests/test_launcher_upgrade.py) | 修复覆盖安装后首页仍显示旧版的问题，安装时校验首页和工作台版本。 |
| [0.3.24](tests/test_worker_fallback.py) | Windows 限制后台进程管理时仍可导入和测量，改善退出与升级时的任务清理。 |
| [0.3.23](tests/test_audit_0323.py) | 修复截面后台任务、升级退出和几何边界问题。构建与验包自动检查版本。 |
| [0.3.22](src/ima/ui/snap_dimensions.py) | 卡扣近景使用双向箭头和尺寸界线，放大图按真实纵横截面绘制，随视角转动。 |
| [0.3.21](src/ima/ui/snap_dimensions.py) | 单扣近景显示扣合量和间隙的双端尺寸线，安装时可创建桌面快捷方式。 |
| [0.3.20](src/ima/ui/snap_patches.py) | 卡扣高亮沿曲边衔接，保留窗口和立柱间的开口，减少背面露空与壳壁误染。 |
| [0.3.19](src/ima/ui/snap_patches.py) | 修正卡扣高亮与根部遮挡，悬停定位、Esc 分层返回。[实体显隐快捷键](src/ima/ui/visibility_keys.py)可在「更多」修改。 |
| [0.3.18](src/ima/ui/snap_focus.py) | 补全卡扣窗口长侧面，支持只看公扣并放大观察两侧。 |
| [0.3.17](src/ima/cad/snap_width.py) | 卡扣近景调透明度，查看扣头、挡面宽度及左右余量。绕扣位旋转，停止后重新标注。 |
| [0.3.16](src/ima/ui/snap_focus.py) | 单击卡扣高亮公母扣，周围半透明。[曲线引线](src/ima/ui/snap_callout.py)跟随模型，剖面单独打开。 |
| [0.3.15](src/ima/application/parallel_check.py) | 单实体首次结构检查时在独立进程转换 STEP，分开识别筋位和柱位，合并结果重绘。 |
| [0.3.14](第三方许可说明.md) | 启动页随屏幕缩放，减少结构检查重复计算和视口重绘。商用分发仍需核对库源码和授权。 |
| [0.3.13](src/ima/ui/analysis_jobs.py) | 隔离后台分析，改进剖切和测量，保存时保留版本号。分析后首次精确测量请保留原 STEP。 |
| [0.3.12](src/ima/ui/snap_meter.py) | 调整卡扣剖切范围，点截面轮廓量厚度、边长和夹角。 |
| [0.3.11](src/ima/ui/snap_section.py) | 原三维视口放大剖切，旋转看公母扣，点空白返回。 |
| [0.3.10](src/ima/ui/snap_section.py) | 单击标注打开[局部剖面](src/ima/cad/snap_section.py)，对照扣合量与间隙。 |
| [0.3.9](docs/11-使用说明.md) | [窗口扣配对](src/ima/features/snap_windows.py)与[三维标注](src/ima/ui/snap_results.py)，支持斜向窗口、分段导入面和部分圆角。 |
| [0.3.8](docs/11-使用说明.md) | 中文安装、直边卡扣配对、应变试算和臂长反推。 |
| [0.3.7](docs/28-Windows安装版.md) | 单文件安装、自选目录、开始菜单和卸载。 |
| [0.3.6](https://github.com/HU-Healer/injection-molded-part-analyzer/releases/tag/v0.3.6-preview) | 结构检查、直边定向、实体剖切和截面测厚。 |
| [0.3.5](docs/27-0.3.5预览版交付.md) | 大模型优先预览，后台精确测量。 |
| [0.3.4](docs/24-0.3.4预览版交付.md) | 分组测量、外形尺寸和模型外观。 |
| [0.3.3](docs/21-0.3.3预览版交付.md) | 视图立方体、测量标注、爆炸和剖切。 |
| [0.3.2](docs/17-0.3.2预览版交付.md) · [0.3.1](docs/15-0.3.1预览版交付.md) | 修复导入校验问题、增加进度和取消操作。 |
| [0.3.0](docs/13-预览版发布说明.md) | Windows 初版预览，STEP 导入和工程分析。 |
