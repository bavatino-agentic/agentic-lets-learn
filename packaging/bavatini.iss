; Inno Setup script - produces dist\Bavatini-Setup.exe (per-user install, no admin rights needed)
#define AppName "Bavatini"
#define AppVersion "1.2.0"

[Setup]
AppId={{C8D2B3F5-6E4A-4B7C-8F32-5D9E1B8E2C46}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Bavatini-Setup
Compression=lzma2/fast
SolidCompression=no
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\Bavatini.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Files]
Source: "..\dist\Bavatini\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\Bavatini.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Bavatini.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Bavatini.exe"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
