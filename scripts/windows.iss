#define Ver "0.3.21-preview"
#define Product "注塑零件分析工具"
#define Package "..\dist\InjectionPartAnalyzer-" + Ver
[Setup]
AppId=HU-Healer.InjectionPartAnalyzer.x64
AppName={#Product}
AppVersion={#Ver}
DefaultDirName={localappdata}\Programs\{#Product}
DisableDirPage=no
DisableProgramGroupPage=yes
ShowLanguageDialog=no
AppVerName={#Product} 0.3.21 预览版
PrivilegesRequired=lowest
CloseApplications=yes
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
[InstallDelete]
Type: files; Name: "{app}\workbench\_internal\PySide6\plugins\platforminputcontexts\qtvirtualkeyboardplugin.dll"; Check: IsExistingWorkbench
Type: files; Name: "{app}\workbench\_internal\PySide6\plugins\imageformats\qpdf.dll"; Check: IsExistingWorkbench
Type: files; Name: "{app}\workbench\_internal\PySide6\Qt6VirtualKeyboard.dll"; Check: IsExistingWorkbench
Type: files; Name: "{app}\workbench\_internal\PySide6\Qt6Pdf.dll"; Check: IsExistingWorkbench
Type: files; Name: "{app}\workbench\_internal\PySide6\Qt6Test.dll"; Check: IsExistingWorkbench
Type: files; Name: "{app}\workbench\_internal\PySide6\QtTest.pyd"; Check: IsExistingWorkbench
Type: files; Name: "{app}\workbench\_internal\PySide6\Qt6Qml.dll"; Check: IsExistingWorkbench
Type: files; Name: "{app}\workbench\_internal\PySide6\Qt6QmlMeta.dll"; Check: IsExistingWorkbench
Type: files; Name: "{app}\workbench\_internal\PySide6\Qt6QmlModels.dll"; Check: IsExistingWorkbench
Type: files; Name: "{app}\workbench\_internal\PySide6\Qt6QmlWorkerScript.dll"; Check: IsExistingWorkbench
Type: files; Name: "{app}\workbench\_internal\PySide6\Qt6Quick.dll"; Check: IsExistingWorkbench
[Files]
Source: "{#Package}\{#Product}.exe"; DestDir: "{app}"
Source: "{#Package}\使用说明.md"; DestDir: "{app}"
Source: "{#Package}\第三方许可说明.md"; DestDir: "{app}"
Source: "{#Package}\build.json"; DestDir: "{app}"
Source: "{#Package}\licenses\*"; DestDir: "{app}\licenses"; Flags: recursesubdirs
Source: "{#Package}\workbench\*"; DestDir: "{app}\workbench"; Flags: recursesubdirs createallsubdirs
[Tasks]
Name: "desktopicon"; Description: "在桌面创建快捷方式"; GroupDescription: "附加选项："
[Icons]
Name: "{userdesktop}\{#Product}"; Filename: "{app}\{#Product}.exe"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userprograms}\{#Product}"; Filename: "{app}\{#Product}.exe"; WorkingDir: "{app}"
[Run]
Filename: "{app}\{#Product}.exe"; Description: "启动{#Product}"; Flags: postinstall nowait skipifsilent
[Languages]
Name: "zhcn"; MessagesFile: "..\third_party\ChineseSimplified.isl"

[Code]
function IsExistingWorkbench: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\build.json')) and FileExists(ExpandConstant('{app}\workbench\注塑零件分析工具.exe'));
end;
