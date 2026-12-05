; ELI v3 - Windows installer for the PyInstaller (frozen) build.
;
; Wraps the one-dir bundle produced by `pyinstaller ELI.spec` (dist\ELI\).
; The legacy packaging\windows\ELI_Setup.iss wraps the source-portable zip
; and is intentionally left untouched.
;
; Build (version is REQUIRED and comes from pyproject.toml / the CI tag):
;   iscc packaging\windows\installer.iss /DMyAppVersion=2.1.0
;
; Installs per-user to {localappdata}\Programs\ELI (no admin rights). The
; bundle directory is user-writable, so the frozen runtime hook keeps all
; settings/models/artifacts beside the app - and Inno's uninstaller only
; removes files it installed, so downloaded models and user data survive
; an uninstall.

#ifndef MyAppVersion
  #pragma error "MyAppVersion not defined - build with: iscc installer.iss /DMyAppVersion=<version from pyproject.toml>"
#endif

#define MyAppName "ELI v3.0"
#define MyAppExeName "ELI.exe"
#define MyServerExeName "ELI-Server.exe"
#define MyAppPublisher "ShadowESC95"
#define MyAppURL "https://github.com/ShadowESC95/ELI_v3.0"
; the website, linked from every page of the wizard and from Windows' list of installed programs
#define MyWebsite "https://geteli.tech"
#define BundleDir "..\..\dist\ELI"

#if !FileExists(BundleDir + "\" + MyAppExeName)
  #pragma error "dist\ELI\ELI.exe not found - run `pyinstaller --noconfirm ELI.spec` first"
#endif

; the licence is shown before anything is installed. LICENSE.txt is made from LICENSE and
; COMMERCIAL_EULA.md by scripts\make_installer_license.py (Inno reads a file without a
; BOM as ANSI)
#if !FileExists("LICENSE.txt")
  #pragma error "packaging\windows\LICENSE.txt not found - run `python scripts\make_installer_license.py` first"
#endif

[Setup]
AppId={{3B8F2A61-9C4D-4E7A-B5F0-8D1E6C2A9F73}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyWebsite}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
AppCopyright=Copyright (C) 2026 Jason Fitzgibbon Bridgeman (GitHub: ShadowESC95) <jaybridgeman0095@gmail.com>. All rights reserved.
LicenseFile=LICENSE.txt
DefaultDirName={localappdata}\Programs\ELI_v3
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\..\dist
OutputBaseFilename=ELI-Setup-{#MyAppVersion}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\desktop\Eli_Icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
; Wizard branding. SetupIconFile only dresses the setup .exe itself — without these
; every page of the installer showed Inno's stock artwork, which is the first thing a
; new user sees of ELI. Must be 24-bit BMP (Inno rejects .png/.ico here); regenerate
; from the app icon with packaging\desktop\generate_wizard_images.py. The second entry
; in each list is the high-DPI variant, picked automatically by display scaling.
WizardImageFile=..\desktop\wizard_large.bmp,..\desktop\wizard_large_989.bmp
WizardSmallImageFile=..\desktop\wizard_small.bmp,..\desktop\wizard_small_138.bmp
VersionInfoVersion={#MyAppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=ELI v3.0 - Local AI Assistant

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: checkedonce
; Only shown when an NVIDIA driver is present (nvcuda.dll) and Windows would let the download run (not
; with Smart App Control on: ELI's programs are not code-signed). Downloads the CUDA llama.cpp build into
; the per-user data root.
Name: "gpupack"; Description: "Download NVIDIA GPU acceleration now (recommended for NVIDIA cards)"; GroupDescription: "GPU:"; Check: CanOfferGpuPack
; Game-save semantics: by default an upgrade KEEPS your settings/memory/models.
; Tick for a clean slate (models and GPU pack are kept — static downloads).
Name: "freshinstall"; Description: "Fresh install — reset ELI's settings and memory (keeps downloaded AI models)"; GroupDescription: "Existing data:"; Flags: unchecked; Check: HasExistingData

[InstallDelete]
; The frozen runtime is versioned as a whole: upgrading over an older install
; must never mix two PyInstaller trees (stale DLLs made llama.dll unloadable
; on upgraded machines). User data lives in {localappdata}\ELI_v3, not here.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Microsoft Visual C++ 2015-2022 runtime — required by llama.cpp/onnxruntime
; on machines that never installed it (CI downloads this next to the bundle).
; Setup's own temporary folder is removed when it closes; it is run from [Code] below.
Source: "..\..\build\vc_redist.x64.exe"; DestDir: "{tmp}"

[Code]
var
  SmartAppControlPage: TOutputMsgWizardPage;
  AfterInstallNote: String;

{ Smart App Control as Windows records it: 0 off, 1 on, 2 evaluating. When it is on, Windows runs a program
  only when it already trusts it or the program is code-signed, and ELI's are not. }
function SmartAppControlOn: Boolean;
var
  State: Cardinal;
begin
  Result := RegQueryDWordValue(HKLM, 'SYSTEM\CurrentControlSet\Control\CI\Policy',
    'VerifiedAndReputablePolicyState', State) and (State = 1);
end;

function HasNvidiaDriver: Boolean;
begin
  Result := FileExists(ExpandConstant('{sys}\nvcuda.dll'));
end;

function CanOfferGpuPack: Boolean;
begin
  Result := HasNvidiaDriver and not SmartAppControlOn;
end;

procedure WebsiteClick(Sender: TObject);
var
  ErrorCode: Integer;
begin
  ShellExec('open', '{#MyWebsite}', '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode);
end;

procedure InitializeWizard;
var
  Link: TNewStaticText;
begin
  { the website, at the foot of every page }
  Link := TNewStaticText.Create(WizardForm);
  Link.Parent := WizardForm;
  Link.Caption := '{#MyWebsite}';
  Link.Cursor := crHand;
  Link.Font.Style := Link.Font.Style + [fsUnderline];
  Link.Font.Color := clHotLight;
  Link.OnClick := @WebsiteClick;
  Link.Left := ScaleX(16);
  Link.Top := WizardForm.CancelButton.Top + (WizardForm.CancelButton.Height - Link.Height) div 2;
  Link.Anchors := [akLeft, akBottom];

  SmartAppControlPage := CreateOutputMsgPage(wpWelcome, 'Smart App Control is on',
    'Windows may refuse to run ELI on this PC.',
    'Smart App Control lets a program run only when Windows already trusts it or the program is ' +
    'code-signed, and this build of ELI is not code-signed. Windows may refuse ELI''s programs and its ' +
    'inference engine; ELI says so when it opens. The GPU acceleration download is not offered while it is on.' + #13#10#13#10 +
    'For ELI to run here, Smart App Control has to be off: Windows Security > App & browser control > ' +
    'Smart App Control. Read Windows'' note there before you switch it: on some versions of Windows it can ' +
    'only be switched on again by resetting Windows.' + #13#10#13#10 +
    'Click Next to install anyway, or Cancel to stop.');
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (SmartAppControlPage <> nil) and (PageID = SmartAppControlPage.ID) and not SmartAppControlOn;
end;

{ Run from here rather than [Run]: a program Windows refuses to start is then a note on the last page, not
  Setup's "Unable to execute file" error in the middle of the install. }
procedure RunAfterInstall;
var
  ResultCode: Integer;
begin
  WizardForm.StatusLabel.Caption := 'Installing Microsoft Visual C++ runtime (required)...';
  if not Exec(ExpandConstant('{tmp}\vc_redist.x64.exe'), '/install /quiet /norestart', '', SW_HIDE,
              ewWaitUntilTerminated, ResultCode) then
    Log('The Visual C++ runtime installer did not start: ' + SysErrorMessage(ResultCode));
  if WizardIsTaskSelected('gpupack') then
  begin
    { ELI-Server.exe is the console build: the user sees the download's progress }
    WizardForm.StatusLabel.Caption := 'Downloading NVIDIA GPU acceleration pack...';
    if not Exec(ExpandConstant('{app}\{#MyServerExeName}'), '--install-gpu-pack', ExpandConstant('{app}'),
                SW_SHOWNORMAL, ewWaitUntilTerminated, ResultCode) then
      AfterInstallNote := 'Windows did not let ELI start the GPU acceleration download (' +
        SysErrorMessage(ResultCode) + '). ELI offers it again when it opens.'
    else if ResultCode <> 0 then
      AfterInstallNote := 'The GPU acceleration pack was not installed; ELI offers it again when it opens. ' +
        'What happened is in ' + ExpandConstant('{localappdata}\ELI_v3\runtime\gpu-pack.log') + '.';
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and (AfterInstallNote <> '') then
    WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption + #13#10#13#10 + AfterInstallNote;
end;

function HasExistingData: Boolean;
begin
  Result := DirExists(ExpandConstant('{localappdata}\ELI_v3'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Root: string;
begin
  if CurStep = ssPostInstall then
    RunAfterInstall;
  { Fresh install: wipe settings/memory/artifacts BEFORE the app first runs.
    models/ and runtime/ (GPU pack) survive - static downloads, no state. }
  if (CurStep = ssInstall) and WizardIsTaskSelected('freshinstall') then
  begin
    Root := ExpandConstant('{localappdata}\ELI_v3');
    DelTree(Root + '\config', True, True, True);
    DelTree(Root + '\artifacts', True, True, True);
    DelTree(Root + '\eli', True, True, True);
    DelTree(Root + '\api', True, True, True);
    DelTree(Root + '\blueprints', True, True, True);
    DelTree(Root + '\docs', True, True, True);
    DelTree(Root + '\eli_docs', True, True, True);
    DeleteFile(Root + '\.eli_frozen_seed_version');
  end;
end;

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\ELI Server (phone and web)"; Filename: "{app}\{#MyServerExeName}"; WorkingDir: "{app}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{autodesktop}\Uninstall ELI v3"; Filename: "{uninstallexe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch ELI"; Flags: postinstall nowait skipifsilent
