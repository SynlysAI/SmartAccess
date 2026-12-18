; SmartAccess 安装包脚本（Inno Setup 6）
; 用法：ISCC.exe /DAppVersion=2.0.0 smartaccess.iss
; 或由 build.bat 在 Nuitka 打包完成后自动调用。
;
; 安装到 Program Files\SmartAccess；用户数据（.env、workspace）放在
; %LOCALAPPDATA%\SmartAccess，与安装目录分离，升级覆盖不会丢数据。

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\run_desktop.dist"
#endif

#define AppName "SmartAccess"
#define AppPublisher "SmartAccess"
#define AppExeName "run_desktop.exe"
#define AppDataName "SmartAccess"

[Setup]
AppId={{B7F3E2A1-4C8D-4E6F-9A0B-1C2D3E4F5A6B}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} v{#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename={#AppName}-Setup-v{#AppVersion}
SetupIconFile=..\resource\icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
; 允许升级安装时覆盖旧版本而不先卸载
UsePreviousAppDir=yes
VersionInfoVersion={#AppVersion}.0
VersionInfoProductName={#AppName}
VersionInfoCompany={#AppPublisher}
LicenseFile=..\LICENSE

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Comment: "实验室桌面执行端"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon; Comment: "实验室桌面执行端"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "启动 {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 只清理安装目录内的程序文件，用户数据在 %LOCALAPPDATA% 不受影响
Type: filesandordirs; Name: "{app}\frontend_dist"
Type: filesandordirs; Name: "{app}\resource"

[Code]
// 升级安装前先关闭正在运行的实例，否则 run_desktop.exe 被占用无法覆盖
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Result := '';
  Exec('taskkill', '/f /im {#AppExeName}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  // 返回非 0 表示没找到进程，属正常情况
  Sleep(800);
end;

// 卸载时询问是否同时删除用户数据（.env 与工作区）
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\{#AppDataName}');
    if DirExists(DataDir) then
    begin
      if MsgBox('是否同时删除用户数据（配置与工作区）？' #13#10 #13#10 +
                '选择「否」将保留：' + DataDir,
                mbConfirmation, MB_YESNO, IDNO) = IDYES then
        DelTree(DataDir, True, True, True);
    end;
  end;
end;
