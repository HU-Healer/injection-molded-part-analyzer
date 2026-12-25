# 0.3.7 Windows 安装版

当前中文安装器沿用原目录，支持桌面快捷方式和卸载。安装后实际占用受磁盘压缩支持影响，见[体积明细](qa/0.3.35-test-report.md)。以下保留初版安装器记录。

使用干净工作区和 Python 3.12 x64，先运行 `scripts/build.ps1`，然后用 Inno Setup 6.7.4 执行 `ISCC.exe scripts\windows.iss`。升级时同步脚本中的 Ver、应用版本和 README 下载链接，在新目录构建并核对输入目录没有额外文件。保留 AppId 供后续版本识别。分发前核对 Inno Setup 的商业许可及代码签名要求。

- 当前用户安装，无需管理员权限。默认在本地应用数据目录的 Programs 下，可改到其他有写权限的位置。仅程序和依赖放到指定目录，快捷方式和卸载登记由 Windows 管理。
- 源码 `f7ee191`。本机独立测试目录含中文和空格。静默指定安装路径后，检查开始菜单、从安装目录运行桌面 STEP 截面测试、卸载并确认保留新增的用户文件。没有人工逐页点击向导，也没有覆盖升级或跨机验收。
- 安装程序 `InjectionPartAnalyzer-0.3.7-preview-x64-Setup.exe`，123387731 字节，SHA-256 `e393ca90aaa075dc69efbc62395b5741a9b973ba96da83df4d6748e1a66aac21`。未签名。旧版 ZIP 保留在历史发行，GitHub 自动提供的源码包不用于安装。

## 为什么先发 x64

核对 Python 3.12 的 [CAD](https://pypi.org/project/cadquery-ocp/7.8.1.1.post1/#files)、[VTK](https://pypi.org/project/vtk/9.3.1/#files) 和 [Qt](https://pypi.org/project/PySide6-Essentials/6.8.3/#files) 锁定版本，Windows 预编译包只有 win_amd64。首页也按 x64 编译。

- x86 32 位需要替换或重建上述依赖及首页，且大模型受进程地址空间限制。暂缓。
- ARM64 先在 Windows 11 ARM 真机测试 x64 模拟环境下的安装、OpenGL、STEP 和卸载。原生版还需 ARM64 工具链、更新或重新编译依赖并做独立回归。当前 x64compatible 允许兼容环境尝试，未经 ARM 验收。
