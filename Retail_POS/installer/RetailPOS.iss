; Inno Setup script for the Retail POS Windows installer.
; Build after PyInstaller (dist\RetailPOS must exist):
;   ISCC.exe /DAppVersion=3.4.0 installer\RetailPOS.iss
; The release workflow does this for every GitHub release.
;
; Installs for the current Windows user (no administrator password needed), adds Start menu
; and optional desktop shortcuts, and registers an uninstaller. Store data lives in
; %LOCALAPPDATA%\RetailPOS and is never touched by installing, updating or uninstalling.

#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif

[Setup]
; Never change AppId: Windows uses it to recognise updates of the same program.
AppId={{6F3C2A51-8B7D-4E19-A2C4-5D9E0B7F1A36}
AppName=Retail POS
AppVersion={#AppVersion}
AppVerName=Retail POS {#AppVersion}
AppPublisher=IliasJf
AppPublisherURL=https://github.com/IliasJf/retail-pos
AppSupportURL=https://github.com/IliasJf/retail-pos/issues
AppUpdatesURL=https://github.com/IliasJf/retail-pos/releases/latest
DefaultDirName={autopf}\Retail POS
DefaultGroupName=Retail POS
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\..\LICENSE
SetupIconFile=retailpos.ico
UninstallDisplayIcon={app}\RetailPOS.exe
UninstallDisplayName=Retail POS
OutputDir=..\dist-installer
OutputBaseFilename=RetailPOS-setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Close a running Retail POS before updating its files.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[CustomMessages]
en.DataKept=Your store data (database, backups and product photos) is kept in %LOCALAPPDATA%\RetailPOS.
fr.DataKept=Les données du magasin (base de données, sauvegardes et photos des produits) sont conservées dans %LOCALAPPDATA%\RetailPOS.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; An update replaces the program's own files completely, so nothing from the old version is left behind.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\RetailPOS\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Retail POS"; Filename: "{app}\RetailPOS.exe"
Name: "{autodesktop}\Retail POS"; Filename: "{app}\RetailPOS.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\RetailPOS.exe"; Description: "{cm:LaunchProgram,Retail POS}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    MsgBox(ExpandConstant('{cm:DataKept}'), mbInformation, MB_OK);
end;
