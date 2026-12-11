; Inno Setup script for G-Track Desktop (the server). Requires Inno Setup 6.
; Build: installer\build_installer.cmd (runs PyInstaller first, then this script).
;
; What it sets up besides the program files:
;   - %ProgramData%\G-Track (config, log, CSV), readable only by SYSTEM and administrators,
;     because config.json holds the database login. Kept on uninstall.
;   - a firewall rule for GTrack.exe (domain and private networks)
;   - the scheduled task "G-Track" that runs it in the background (installer\register_task.ps1)

#define MyAppName "G-Track Desktop"
; Keep in step with gtrack/__init__.py
#define MyAppVersion "1.2.0"
#define MyAppPublisher "GraphicArt AG"
#define MyAppURL "https://www.graphicart.ch"
#define MyAppExeName "GTrack.exe"
#define TaskName "G-Track"

[Setup]
AppId={{23532C41-748F-404D-A026-D08E4ADE869F}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
; Paths below are relative to desktop\, not to this folder.
SourceDir=..
DefaultDirName={autopf}\G-Track
DisableProgramGroupPage=yes
OutputDir=installer_output
OutputBaseFilename=G-Track-Desktop_Setup_v{#MyAppVersion}
SetupIconFile=assets\icons\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; The running copies are stopped in PrepareToInstall; the background one runs as SYSTEM, which
; the Restart Manager can't close.
CloseApplications=no

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Messages]
FinishedLabel=G-Track Desktop läuft jetzt im Hintergrund und startet mit Windows, auch ohne Anmeldung.%n%nZum Einrichten im Startmenü «G-Track Desktop» öffnen. Beim Schliessen des Fensters übernimmt wieder der Hintergrund.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Dirs]
Name: "{commonappdata}\G-Track"; Flags: uninsneveruninstall

[InstallDelete]
; Libraries of the previous version; the new ones are copied fresh.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\GTrack\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "installer\register_task.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
; Runs elevated like Setup itself: GTrack.exe asks for admin rights anyway.
Filename: "{app}\{#MyAppExeName}"; Description: "G-Track Desktop öffnen"; Flags: nowait postinstall skipifsilent runascurrentuser

[Code]
function RunHidden(const FileName, Params: String): Integer;
var
  ResultCode: Integer;
begin
  if not Exec(FileName, Params, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    ResultCode := -1;
  Result := ResultCode;
end;

function PowerShell: String;
begin
  Result := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
end;

procedure Warn(const Text: String);
begin
  SuppressibleMsgBox(Text, mbError, MB_OK, IDOK);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  // Update: stop the background task and an open window so their files can be replaced.
  RunHidden(ExpandConstant('{sys}\schtasks.exe'), '/End /TN "{#TaskName}"');
  RunHidden(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#MyAppExeName}');
  Sleep(1000);
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  DataDir, Exe: String;
begin
  if CurStep <> ssPostInstall then
    Exit;
  DataDir := ExpandConstant('{commonappdata}\G-Track');
  Exe := ExpandConstant('{app}\{#MyAppExeName}');

  // Only SYSTEM (S-1-5-18) and Administrators (S-1-5-32-544): config.json holds the DB login.
  if RunHidden(ExpandConstant('{sys}\icacls.exe'),
       '"' + DataDir + '" /inheritance:r /grant:r *S-1-5-18:(OI)(CI)F *S-1-5-32-544:(OI)(CI)F') <> 0 then
    Warn('Die Berechtigungen für ' + DataDir + ' konnten nicht gesetzt werden.');

  RunHidden(ExpandConstant('{sys}\netsh.exe'), 'advfirewall firewall delete rule name="{#TaskName}"');
  if RunHidden(ExpandConstant('{sys}\netsh.exe'),
       'advfirewall firewall add rule name="{#TaskName}" dir=in action=allow program="' + Exe +
       '" enable=yes profile=domain,private') <> 0 then
    Warn('Die Firewall-Regel konnte nicht angelegt werden. Die Handys erreichen den Server so evtl. nicht.');

  if RunHidden(PowerShell, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\register_task.ps1') +
       '" -Exe "' + Exe + '"') <> 0 then
    Warn('Die Hintergrundaufgabe «{#TaskName}» konnte nicht eingerichtet werden. G-Track startet so nicht mit Windows.');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep <> usUninstall then
    Exit;
  RunHidden(PowerShell, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\register_task.ps1') + '" -Remove');
  RunHidden(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#MyAppExeName}');
  RunHidden(ExpandConstant('{sys}\netsh.exe'), 'advfirewall firewall delete rule name="{#TaskName}"');
end;
