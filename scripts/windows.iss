#define ReleaseVersion "0.3.35"
#define Ver ReleaseVersion + "-preview"
#define Product "注塑零件分析工具"
#define Package "..\dist\InjectionPartAnalyzer-" + Ver
#define PackagePath AddBackslash(SourcePath) + Package
#if GetVersionNumbersString(PackagePath + "\" + Product + ".exe") != ReleaseVersion + ".0"
  #error Launcher version mismatch
#endif
#if GetVersionNumbersString(PackagePath + "\workbench\" + Product + ".exe") != ReleaseVersion + ".0"
  #error Workbench version mismatch
#endif
[Setup]
VersionInfoVersion={#ReleaseVersion}.0
AppId=HU-Healer.InjectionPartAnalyzer.x64
AppName={#Product}
AppVersion={#Ver}
DefaultDirName={localappdata}\Programs\{#Product}
DisableDirPage=no
DisableProgramGroupPage=yes
ShowLanguageDialog=no
AppVerName={#Product} {#ReleaseVersion} 预览版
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
Compression=lzma2/ultra64
SolidCompression=yes
LZMADictionarySize=131072
LZMANumFastBytes=128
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
; Always replace both private entry points, even on a same-version repair.
Source: "{#Package}\{#Product}.exe"; DestDir: "{app}"; Flags: ignoreversion; AfterInstall: VerifyInstalledVersion
Source: "{#Package}\workbench\{#Product}.exe"; DestDir: "{app}\workbench"; Flags: ignoreversion; AfterInstall: VerifyInstalledVersion
Source: "{#Package}\使用说明.md"; DestDir: "{app}"
Source: "{#Package}\第三方许可说明.md"; DestDir: "{app}"
Source: "{#Package}\build.json"; DestDir: "{app}"
Source: "{#Package}\licenses\*"; DestDir: "{app}\licenses"; Flags: recursesubdirs
; Replace private application copies only. Never install runtime files into Windows.
Source: "{#Package}\workbench\*"; Excludes: "\{#Product}.exe"; DestDir: "{app}\workbench"; Flags: ignoreversion recursesubdirs createallsubdirs
[Tasks]
Name: "desktopicon"; Description: "在桌面创建快捷方式"; GroupDescription: "附加选项："
[Icons]
Name: "{userdesktop}\{#Product}"; Filename: "{app}\{#Product}.exe"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userprograms}\{#Product}"; Filename: "{app}\{#Product}.exe"; WorkingDir: "{app}"
[Run]
Filename: "{app}\{#Product}.exe"; Description: "启动{#Product}"; Flags: postinstall nowait skipifsilent; Check: EntriesVerified
[Languages]
Name: "zhcn"; MessagesFile: "..\third_party\ChineseSimplified.isl"

[Code]
var
  VerifiedEntries: Integer;

procedure VerifyInstalledVersion;
var
  Path, Actual: String;
begin
  Path := ExpandConstant(CurrentFileName);
  if GetVersionNumbersString(Path, Actual) and (Actual = '{#ReleaseVersion}.0') then begin
    VerifiedEntries := VerifiedEntries + 1;
    Log('Verified installed version ' + Actual + ' ' + Path);
  end else
    Log('Version verification failed for ' + Path);
end;

function EntriesVerified: Boolean;
begin
  Result := VerifiedEntries = 2;
end;

function OldLibrary(RelativeName, Digest: String): Boolean;
var
  Path: String;
begin
  Result := False;
  Path := ExpandConstant('{app}\') + RelativeName;
  if FileExists(Path) and FileExists(ExpandConstant('{app}\build.json')) then
    try
      Result := CompareText(GetSHA256OfFile(Path), Digest) = 0;
    except
      Log('Skipping unverifiable legacy library');
    end;
end;

procedure CompressLibraries(Names: String);
var
  ExitCode: Integer;
begin
  { Windows transparent executable compression. Unsupported drives keep plain files. }
  if not Exec(ExpandConstant('{sys}\compact.exe'), '/C /EXE:LZX /F /Q /I' + Names,
              ExpandConstant('{app}\workbench\_internal'), SW_HIDE, ewWaitUntilTerminated, ExitCode)
     or (ExitCode <> 0) then
    Log('Optional file compression unavailable for this batch');
end;

#include "..\build\runtime-files.iss"

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and EntriesVerified then begin
    CompactRuntime;
    CompressLibraries(ExpandConstant(' "..\{#Product}.exe" "..\..\licenses\BINARIES.sha256" "..\..\{#Product}.exe" "{uninstallexe}"'));
  end;
  if (CurStep = ssPostInstall) and not EntriesVerified then
    SuppressibleMsgBox('首页或工作台版本校验失败，请退出软件后重新安装。', mbError, MB_OK, IDOK);
end;

function GetCustomSetupExitCode: Integer;
begin
  if EntriesVerified then Result := 0 else Result := 20;
end;

function IsExistingWorkbench: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\build.json')) and FileExists(ExpandConstant('{app}\workbench\注塑零件分析工具.exe'));
end;

// Only ask visible application windows in the selected install directory to
// close. Never send close to owned dialogs or the overlay windows.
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
function WindowVisible(W: HWND): Boolean;
  external 'IsWindowVisible@user32.dll stdcall';
function WindowEnabled(W: HWND): Boolean;
  external 'IsWindowEnabled@user32.dll stdcall';

function MainCandidate(W: HWND): Boolean;
begin
  Result := WindowVisible(W) and (Following(W, 4) = 0);  // GW_OWNER
end;

function CloseAndWait(W: HWND; Pid: Cardinal; H: THandle): Boolean;
var
  Tick: Integer;
  Current: Cardinal;
  Blocked: Boolean;
begin
  Result := False;
  Blocked := False;
  for Tick := 0 to 99 do begin
    if WaitExit(H, 0) = 0 then begin
      Result := True;
      exit;
    end;
    Current := 0;
    WindowPid(W, Current);
    if (Current = Pid) and MainCandidate(W) then begin
      // A modal confirmation disables its owner. Once seen, leave any
      // cancellation decision to the user until a fresh installation retry.
      if not WindowEnabled(W) then Blocked := True;
      if not Blocked and ((Tick mod 10) = 0) then begin
        Log('Requesting application shutdown before upgrade');
        PostMessage(W, $0010, 0, 0);
      end;
    end;
    if WaitExit(H, 100) = 0 then begin
      Result := True;
      exit;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  W, Next: HWND;
  H: THandle;
  Pid, Size: Cardinal;
  Path: String;
  Steps: Integer;
begin
  Result := '';
  W := NextWindow(0);
  Steps := 0;
  while (W <> 0) and (Steps < 8192) do begin
    Steps := Steps + 1;
    Next := Following(W, 2);
    if MainCandidate(W) then begin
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
            if not CloseAndWait(W, Pid, H) then begin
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
