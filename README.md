# 注塑零件分析工具

给结构工程师使用的 Windows 本地工具。打开 STEP，量尺寸、剖切、找加强筋和 BOSS 柱，检查公母扣和拔模方向，再把需复核的位置与依据导出为报告。

**[下载 Windows x64 安装程序 · 0.3.36 预览版](https://github.com/HU-Healer/injection-molded-part-analyzer/releases/download/v0.3.36-preview/InjectionPartAnalyzer-0.3.36-preview-x64-Setup.exe)**　·　[使用说明](docs/11-使用说明.md)　·　[历史发行](https://github.com/HU-Healer/injection-molded-part-analyzer/releases)

下载 `Setup.exe`，双击后可选择安装文件夹，并可选择在桌面创建快捷方式。升级时安装程序会沿用上次的目录，无需为版本号新建文件夹。无需解压或另装 Python。

安装包约 58.71 MB。上一版 0.3.35 本机 NTFS 覆盖安装后约占 89.51 MB，安装时需先展开约 288 MB。不支持透明压缩的卷会保留展开大小。缓存和运行内存另计。

适用 Intel / AMD 64 位 Windows 10、11。32 位 Windows 不支持。Windows 11 ARM64 的 x64 模拟运行尚未验证。

## 新对话从哪里接手？

**[项目状态与接手步骤](docs/项目状态.md)　·　[历次需求和版本对照](docs/需求与版本.md)　·　[本轮自检与体积](docs/qa/0.3.36-test-report.md)**

0.3.36 增加[实体诊断与只读修复预览](docs/qa/0.3.36-test-report.md)，点击实体校验告警即可定位。

上一版 0.3.35 修复串行结构检查和导入响应问题。本机已验证从 0.3.34 升级、桌面快捷方式、筋柱高亮、卡扣和剖切。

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

## 如何查版本

`0.3` 代表一个预览系列，`0.3.5` 和 `0.3.35` 是两次不同的更新。文档名前的数字是目录编号。按具体问题查[版本对照表](docs/需求与版本.md)，按最初约定查[原始需求](docs/03-需求确认清单.md)，按实际测过的范围查[验收记录](docs/qa)。
