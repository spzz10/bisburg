; BISburg: per-user installer (D-owner-2026-12-04-localedit.11). No admin, no UAC prompt.
; Installs to %LOCALAPPDATA%\Programs\BISburg: an embedded Python, the editor (pd2save + localedit) and
; llama.cpp's Vulkan build. The model (3 GB) is downloaded by the editor on first start, not by this installer.
; Unsigned: Windows shows "Unknown Publisher" (no signing certificate, owner 2026-11-21).
; Built by build.sh (Inno Setup in a container); `build/` is made by it.

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
CloseApplications=force
AppId={{5D2C7A10-4C1E-4E7A-9C2B-2026120400A1}
AppName=BISburg
AppVersion={#AppVersion}
AppPublisher=BISburg
AppPublisherURL=https://github.com/spzz10/bisburg
AppSupportURL=https://github.com/spzz10/bisburg/issues
DefaultDirName={localappdata}\Programs\BISburg
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
OutputDir=out
OutputBaseFilename=BISburg-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=BISburg

[Files]
Source: "build\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\BISburg"; Filename: "{app}\python\pythonw.exe"; Parameters: "-X utf8 -m localedit.app"; WorkingDir: "{app}\app"; Comment: "Edit your PD2 single-player characters by chatting"
Name: "{userdesktop}\BISburg"; Filename: "{app}\python\pythonw.exe"; Parameters: "-X utf8 -m localedit.app"; WorkingDir: "{app}\app"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-X utf8 -m localedit.app --started-by {param:STARTEDBY|installer}"; WorkingDir: "{app}\app"; Description: "Start BISburg"; Flags: postinstall nowait

[UninstallDelete]
; the 3 GB model and the extracted tables; the backups of your characters and the config stay
Type: filesandordirs; Name: "{localappdata}\BISburg\model"
Type: filesandordirs; Name: "{localappdata}\BISburg\tables"
Type: filesandordirs; Name: "{localappdata}\PD2ChatEditor\model"
Type: filesandordirs; Name: "{localappdata}\PD2ChatEditor\tables"
Type: filesandordirs; Name: "{app}"
