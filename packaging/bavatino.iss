; Inno Setup script - produces dist\Bavatino-Setup.exe (per-user install, no admin rights needed)
#define AppName "Bavatino"
#define AppVersion "1.1.0"

[Setup]
AppId={{B7C1A2E4-5D3F-4A6B-9E21-4C8F0A7D1B35}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Bavatino-Setup
Compression=lzma2/fast
SolidCompression=no
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\Bavatino.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Files]
Source: "..\dist\Bavatino\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\Bavatino.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Bavatino.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Bavatino.exe"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
