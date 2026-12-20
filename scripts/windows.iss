#define Ver "0.3.7-preview"
#define Product "注塑零件分析工具"
#define Package "..\dist\InjectionPartAnalyzer-" + Ver
[Setup]
AppId=HU-Healer.InjectionPartAnalyzer.x64
AppName={#Product}
AppVersion={#Ver}
DefaultDirName={localappdata}\Programs\{#Product}
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
OutputDir=..\dist
OutputBaseFilename=InjectionPartAnalyzer-{#Ver}-x64-Setup
SetupIconFile=..\src\ima\resources\icons\app.ico
UninstallDisplayIcon={app}\{#Product}.exe
Compression=lzma2/fast
SolidCompression=yes
[Files]
Source: "{#Package}\{#Product}.exe"; DestDir: "{app}"
Source: "{#Package}\使用说明.md"; DestDir: "{app}"
Source: "{#Package}\licenses\*"; DestDir: "{app}\licenses"; Flags: recursesubdirs
Source: "{#Package}\workbench\*"; DestDir: "{app}\workbench"; Flags: recursesubdirs createallsubdirs
[Icons]
Name: "{userprograms}\{#Product}"; Filename: "{app}\{#Product}.exe"; WorkingDir: "{app}"
[Run]
Filename: "{app}\{#Product}.exe"; Description: "启动{#Product}"; Flags: postinstall nowait skipifsilent
[Messages]
SetupWindowTitle=安装 %1
ButtonBack=上一步(&B)
ButtonNext=下一步(&N)
ButtonInstall=安装(&I)
ButtonCancel=取消
ButtonFinish=完成(&F)
ButtonWizardBrowse=浏览(&R)…
ButtonOK=确定
ButtonNewFolder=新建文件夹
ButtonYes=是
ButtonNo=否
BrowseDialogTitle=选择文件夹
BrowseDialogLabel=请选择安装位置。
WizardSelectDir=选择安装位置
SelectDirDesc=将 [name] 安装到哪个文件夹？
SelectDirLabel3=程序和运行组件将安装在以下位置。
SelectDirBrowseLabel=点击“浏览”更换目录，或点击“下一步”继续。
DiskSpaceMBLabel=至少需要 [mb] MB 可用空间。
WizardReady=准备安装
ReadyLabel1=即将安装 [name]。
ReadyLabel2a=点击“安装”继续，或返回上一步更改位置。
ReadyMemoDir=安装位置
WizardInstalling=正在安装
InstallingLabel=正在安装 [name]，请稍候。
FinishedHeadingLabel=[name] 安装完成
FinishedLabel=可以从开始菜单打开程序。点击“完成”退出安装向导。
ConfirmUninstall=确定卸载 %1 及其组件吗？
UninstalledAll=已卸载 %1。
