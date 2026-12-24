#define Ver "0.3.23-preview"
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
AppVerName={#Product} 0.3.23 预览版
PrivilegesRequired=lowest
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll,*.pyd
RestartApplications=no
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

// Only ask visible application windows in the selected install directory to
// close. Workers have no message loop and follow their owner's Job Object.
function NextWindow(After: HWND): HWND;
  external 'GetTopWindow@user32.dll stdcall';
function Following(W: HWND; Cmd: Cardinal): HWND;
  external 'GetWindow@user32.dll stdcall';
function WindowPid(W: HWND; var Pid: Cardinal): Cardinal;
  external 'GetWindowThreadProcessId@user32.dll stdcall';
function ProcessHandle(Access: Cardinal; Inherit: Boolean; Pid: Cardinal): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function ImageName(H: THandle; Flags: Cardinal; Buffer: String; var Size: Cardinal): Boolean;
  external 'QueryFullProcessImageNameW@kernel32.dll stdcall';
function ReleaseHandle(H: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';
function WaitExit(H: THandle; Timeout: Cardinal): Cardinal;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function Caption(W: HWND; Buffer: String; Size: Integer): Integer;
  external 'GetWindowTextW@user32.dll stdcall';

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  W, Next: HWND;
  H: THandle;
  Pid, Size: Cardinal;
  Title, Path: String;
  Steps: Integer;
begin
  Result := '';
  W := NextWindow(0);
  Steps := 0;
  while (W <> 0) and (Steps < 8192) do begin
    Steps := Steps + 1;
    Next := Following(W, 2);
    SetLength(Title, 128);
    SetLength(Title, Caption(W, Title, 128));
    if Pos('{#Product} ', Title) = 1 then begin
      Pid := 0;
      WindowPid(W, Pid);
      H := ProcessHandle($101000, False, Pid);
      if H <> 0 then try
        Size := 32768;
        SetLength(Path, Size);
        if ImageName(H, 0, Path, Size) then begin
          SetLength(Path, Size);
          if (CompareText(Path, ExpandConstant('{app}\{#Product}.exe')) = 0) or
             (CompareText(Path, ExpandConstant('{app}\workbench\{#Product}.exe')) = 0) then begin
            Log('Requesting application shutdown before upgrade');
            PostMessage(W, $0010, 0, 0);
            if WaitExit(H, 10000) <> 0 then begin
              Result := '请保存项目并关闭注塑零件分析工具，等待任务结束后再重试。';
              exit;
            end;
            Next := NextWindow(0);
          end;
        end;
      finally
        ReleaseHandle(H);
      end;
    end;
    W := Next;
  end;
end;
