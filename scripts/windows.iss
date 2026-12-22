#define Ver "0.3.13-preview"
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
AppVerName={#Product} 0.3.13 预览版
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
[Files]
Source: "{#Package}\{#Product}.exe"; DestDir: "{app}"
Source: "{#Package}\使用说明.md"; DestDir: "{app}"
Source: "{#Package}\build.json"; DestDir: "{app}"
Source: "{#Package}\licenses\*"; DestDir: "{app}\licenses"; Flags: recursesubdirs
Source: "{#Package}\workbench\*"; DestDir: "{app}\workbench"; Flags: recursesubdirs createallsubdirs
[Icons]
Name: "{userprograms}\{#Product}"; Filename: "{app}\{#Product}.exe"; WorkingDir: "{app}"
[Run]
Filename: "{app}\{#Product}.exe"; Description: "启动{#Product}"; Flags: postinstall nowait skipifsilent
[Languages]
Name: "zhcn"; MessagesFile: "..\third_party\ChineseSimplified.isl"
