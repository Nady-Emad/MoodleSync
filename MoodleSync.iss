[Setup]
AppId=MoodleSync
AppName=MoodleSync
AppVersion=2.5
DefaultDirName={autopf}\MoodleSync
DefaultGroupName=MoodleSync
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DisableDirPage=no
DisableProgramGroupPage=yes
OutputDir=release
OutputBaseFilename=MoodleSync_Setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\MoodleSync.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
[Files]
Source: "dist\MoodleSync\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{autoprograms}\MoodleSync"; Filename: "{app}\MoodleSync.exe"
Name: "{autodesktop}\MoodleSync"; Filename: "{app}\MoodleSync.exe"; Tasks: desktopicon
[Run]
Filename: "{app}\MoodleSync.exe"; Description: "Launch MoodleSync"; Flags: nowait postinstall skipifsilent runasoriginaluser
