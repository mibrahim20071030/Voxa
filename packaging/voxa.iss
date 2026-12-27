; Makes dist\Voxa-Setup-<version>.exe out of dist\Voxa, which packaging\voxa.spec builds first. From the repo root:
;   ISCC.exe packaging\voxa.iss
; Voxa itself goes to %LOCALAPPDATA%\Programs\Voxa. The user's data is in %LOCALAPPDATA%\Voxa, which Setup never touches.

#define Version "0.1.0"

[Setup]
; Never change AppId: Windows uses it to see that a new version belongs to the installed one.
AppId={{2C5C83B5-0C0A-4C0E-9B1E-5B6B0E1D7A47}
AppName=Voxa
AppVersion={#Version}
AppPublisher=Voxa
PrivilegesRequired=lowest
DefaultDirName={autopf}\Voxa
DisableDirPage=yes
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
; Voxa closes itself when Setup asks (see VoxaClosed).
CloseApplications=no
OutputDir=..\dist
OutputBaseFilename=Voxa-Setup-{#Version}
SetupIconFile=..\build\voxa.ico
UninstallDisplayIcon={app}\Voxa.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=no
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4

[Tasks]
Name: "desktopicon"; Description: "Put an icon on the desktop"; Flags: unchecked

[InstallDelete]
; Files of the old version that the new one no longer has.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Voxa\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Voxa"; Filename: "{app}\Voxa.exe"
Name: "{autodesktop}\Voxa"; Filename: "{app}\Voxa.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Voxa.exe"; Description: "Open Voxa"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Code]
const
  RunningMutex = 'Voxa';
  QuitEvent = 'Voxa.quit';
  MayChangeEvent = 2;
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
  GenericCredential = 1;
  StillRunning = 'Voxa is still running. Right-click its icon near the clock, choose Quit Voxa, and try again.';

var
  RemoveData: Boolean;

function OpenEvent(Access: DWORD; Inherit: BOOL; Name: String): THandle;
  external 'OpenEventW@kernel32.dll stdcall';
function SetEvent(Event: THandle): BOOL;
  external 'SetEvent@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';
function CredDelete(Name: String; Kind: DWORD; Flags: DWORD): BOOL;
  external 'CredDeleteW@advapi32.dll stdcall';

// Asks a running Voxa to quit, the same way as Quit Voxa in its menu, and waits up to 30 seconds for it.
function VoxaClosed: Boolean;
var
  Event: THandle;
  Tries: Integer;
begin
  Result := not CheckForMutexes(RunningMutex);
  if Result then
    Exit;
  Event := OpenEvent(MayChangeEvent, False, QuitEvent);
  if Event <> 0 then
  begin
    SetEvent(Event);
    CloseHandle(Event);
  end;
  for Tries := 1 to 60 do
  begin
    Sleep(500);
    Result := not CheckForMutexes(RunningMutex);
    if Result then
    begin
      Sleep(1000);  // Windows needs a moment to let go of its files
      Exit;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not VoxaClosed then
    Result := StillRunning;
end;

procedure DeleteUserData;
var
  Data: String;
begin
  Data := ExpandConstant('{localappdata}\Voxa');
  DelTree(Data + '\voxa*.db*', False, True, False);
  DelTree(Data + '\voxa.log*', False, True, False);
  DelTree(Data + '\models', True, True, True);
  DelTree(Data + '\llama', True, True, True);
  RemoveDir(Data);  // only works when nothing else is in it
  // The names that the keyring library gives to the keys of the service "Voxa".
  CredDelete('Voxa', GenericCredential, 0);
  CredDelete('claude@Voxa', GenericCredential, 0);
  CredDelete('gemini@Voxa', GenericCredential, 0);
  CredDelete('deepseek@Voxa', GenericCredential, 0);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    if not VoxaClosed then
    begin
      SuppressibleMsgBox(StillRunning, mbError, MB_OK, IDOK);
      Abort;
    end;
    // A silent uninstall keeps everything.
    if not UninstallSilent then
      RemoveData := SuppressibleMsgBox(
        'Also delete your history, settings, dictionary, snippets, saved API keys and the downloaded models?' + #13#10#13#10 +
        'Choose No to keep them for when you install Voxa again.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES;
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    // Voxa writes this itself, for "Start with Windows".
    RegDeleteValue(HKEY_CURRENT_USER, RunKey, 'Voxa');
    if RemoveData then
      DeleteUserData;
  end;
end;
