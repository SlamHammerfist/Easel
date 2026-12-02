; Inno Setup script for Easel.  Build with:  .\build.ps1 -Installer
;
; Easel runs on the bundled, signed pythonw.exe (Python Software Foundation) rather than a
; home-built .exe, so Windows Smart App Control lets it run.
#define AppName "Easel"
#ifndef AppVersion
  #define AppVersion "0.0.0"  ; normally passed in by build.ps1 from easel\__init__.py
#endif
#ifndef InstallerBuild
  #define InstallerBuild "0"  ; 4th part of the setup's file version; build.ps1 bumps it to re-roll Smart App Control
#endif
#define AppUserModelID "Easel.Image.1"
#define Launcher "{app}\runtime\pythonw.exe"
#define LaunchArgs '-E -s ""{app}\app\easel_main.py""'
#define AppIcon "{app}\app\easel.ico"

[Setup]
AppId={{8F1B6C2E-3A47-4D59-9E2B-6C1D7A54E0B3}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
AppPublisherURL=https://github.com/SlamHammerfist/Easel
AppUpdatesURL=https://github.com/SlamHammerfist/Easel/releases
LicenseFile=..\LICENSE
VersionInfoVersion={#AppVersion}.{#InstallerBuild}
VersionInfoDescription={#AppName} image editor
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Per-user install by default (no admin needed); the user may choose "all users".
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Easel-Setup-{#AppVersion}
SetupIconFile=..\easel.ico
UninstallDisplayIcon={#AppIcon}
UninstallDisplayName={#AppName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "openwith"; Description: "Add Easel to the ""Open with"" menu for images (PNG, JPEG, WebP, BMP, GIF, TIFF, ORA)"; GroupDescription: "File types:"

[UninstallDelete]
; in-place updates may add files the installer never logged; remove the whole app folder
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\app.new"
Type: filesandordirs; Name: "{app}\app.old"

[Files]
Source: "..\dist\EaselApp\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{#Launcher}"; Parameters: "{#LaunchArgs}"; WorkingDir: "{app}\app"; IconFilename: "{#AppIcon}"; AppUserModelID: "{#AppUserModelID}"; Comment: "Edit photos and images"
Name: "{autodesktop}\{#AppName}"; Filename: "{#Launcher}"; Parameters: "{#LaunchArgs}"; WorkingDir: "{app}\app"; IconFilename: "{#AppIcon}"; AppUserModelID: "{#AppUserModelID}"; Tasks: desktopicon

[Registry]
; ProgID used for "Open with" (Windows lets the user pick the default themselves).
Root: HKA; Subkey: "Software\Classes\Easel.Image"; ValueType: string; ValueName: ""; ValueData: "Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Easel.Image"; ValueType: string; ValueName: "AppUserModelID"; ValueData: "{#AppUserModelID}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Easel.Image\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{#AppIcon}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Easel.Image\Application"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#AppName}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Easel.Image\Application"; ValueType: string; ValueName: "ApplicationIcon"; ValueData: "{#AppIcon}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Easel.Image\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Easel.Image\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{#Launcher}"" {#LaunchArgs} ""%1"""; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.png\OpenWithProgids"; ValueType: string; ValueName: "Easel.Image"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.jpg\OpenWithProgids"; ValueType: string; ValueName: "Easel.Image"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.jpeg\OpenWithProgids"; ValueType: string; ValueName: "Easel.Image"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.webp\OpenWithProgids"; ValueType: string; ValueName: "Easel.Image"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.bmp\OpenWithProgids"; ValueType: string; ValueName: "Easel.Image"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.gif\OpenWithProgids"; ValueType: string; ValueName: "Easel.Image"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.tif\OpenWithProgids"; ValueType: string; ValueName: "Easel.Image"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.tiff\OpenWithProgids"; ValueType: string; ValueName: "Easel.Image"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.ora\OpenWithProgids"; ValueType: string; ValueName: "Easel.Image"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith

[Run]
Filename: "{#Launcher}"; Parameters: "{#LaunchArgs}"; WorkingDir: "{app}\app"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; after an in-app (silent) update, start Easel again - as the user, not elevated
Filename: "{#Launcher}"; Parameters: "{#LaunchArgs}"; WorkingDir: "{app}\app"; Flags: nowait runasoriginaluser; Check: WizardSilent
