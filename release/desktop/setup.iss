[Setup]
AppId=MediaAgent.Desktop
AppName=MediaAgent
AppVersion={#CurrentVersion}
VersionInfoVersion={#CurrentVersion}.0
PrivilegesRequired=lowest
ArchitecturesAllowed={#Architecture}
DefaultDirName={localappdata}\Programs\MediaAgent
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\MediaAgent.exe
SetupIconFile={#AppIcon}
OutputBaseFilename={#InstallerName}
OutputDir={#TargetDir}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
RestartApplications=no

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\MediaAgent"; Filename: "{app}\MediaAgent.exe"

[Run]
Filename: "{app}\MediaAgent.exe"; Description: "{cm:LaunchProgram,MediaAgent}"; Flags: nowait postinstall skipifsilent
