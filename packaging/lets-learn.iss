; Inno Setup script - produces dist\Lets-Learn-Setup.exe
; Configures http://bavatini-lets-learn/ and http://bavatini-api:8000 (hosts entry + port 80 -> 8501 forwarding) during install and removes them on uninstall.
#define AppName "Lets Learn"
#define AppVersion "1.3.3"

[Setup]
AppId={{D9E3C4A6-7F5B-4C8D-9A43-6E0F2C9F3D57}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
PrivilegesRequired=admin
OutputDir=..\dist
OutputBaseFilename=Lets-Learn-Setup
Compression=lzma2/fast
SolidCompression=no
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\Lets Learn.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Files]
Source: "..\dist\Lets Learn\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\Lets Learn.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Lets Learn.exe"; Tasks: desktopicon

[Run]
Filename: "{sys}\netsh.exe"; Parameters: "interface portproxy add v4tov4 listenaddress=127.0.0.1 listenport=80 connectaddress=127.0.0.1 connectport=8501"; Flags: runhidden; StatusMsg: "Configuring http://bavatini-lets-learn/..."
Filename: "{app}\Lets Learn.exe"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "interface portproxy delete v4tov4 listenaddress=127.0.0.1 listenport=80"; Flags: runhidden; RunOnceId: "RemoveLetsLearnPortProxy"

[Code]
const
  HostsEntry = '127.0.0.1 bavatini-lets-learn bavatini-api # Lets Learn';

procedure AddHostsEntry();
var
  HostsPath: String;
  Lines: TArrayOfString;
  NewLines: TArrayOfString;
  I: Integer;
  Count: Integer;
  LineLower: String;
begin
  HostsPath := ExpandConstant('{sys}\drivers\etc\hosts');
  if FileExists(HostsPath) then
  begin
    if LoadStringsFromFile(HostsPath, Lines) then
    begin
      for I := 0 to GetArrayLength(Lines) - 1 do
      begin
        LineLower := LowerCase(Lines[I]);
        if (Pos('bavatini-lets-learn', LineLower) > 0) and (Pos('bavatini-api', LineLower) > 0) then
          Exit;
      end;
      Count := 0;
      SetArrayLength(NewLines, GetArrayLength(Lines) + 1);
      for I := 0 to GetArrayLength(Lines) - 1 do
      begin
        LineLower := LowerCase(Lines[I]);
        if (Pos('local-bavatini', LineLower) = 0) and (Pos('# lets learn', LineLower) = 0) then
        begin
          NewLines[Count] := Lines[I];
          Count := Count + 1;
        end;
      end;
      NewLines[Count] := HostsEntry;
      SetArrayLength(NewLines, Count + 1);
      SaveStringsToFile(HostsPath, NewLines, False);
    end;
  end;
end;

procedure RemoveHostsEntry();
var
  HostsPath: String;
  Lines: TArrayOfString;
  NewLines: TArrayOfString;
  I, Count: Integer;
  LineLower: String;
begin
  HostsPath := ExpandConstant('{sys}\drivers\etc\hosts');
  if LoadStringsFromFile(HostsPath, Lines) then
  begin
    Count := 0;
    SetArrayLength(NewLines, GetArrayLength(Lines));
    for I := 0 to GetArrayLength(Lines) - 1 do
    begin
      LineLower := LowerCase(Lines[I]);
      if (Pos('bavatini-lets-learn', LineLower) = 0) and (Pos('bavatini-api', LineLower) = 0) and (Pos('local-bavatini', LineLower) = 0) and (Pos('# lets learn', LineLower) = 0) then
      begin
        NewLines[Count] := Lines[I];
        Count := Count + 1;
      end;
    end;
    SetArrayLength(NewLines, Count);
    SaveStringsToFile(HostsPath, NewLines, False);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    AddHostsEntry();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveHostsEntry();
end;
