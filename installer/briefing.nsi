; Briefing installer (NSIS 3). Build:  makensis installer/briefing.nsi
; Needs uv.exe (Windows build, from Astral) next to this file at build time.
;
; What it installs, all for the current user only (no admin rights needed):
;   Documents\Briefing          the app, your presets and your briefings
;   %LOCALAPPDATA%\Briefing     Python 3.11, its packages, and the uninstaller
;   via winget (Microsoft):     ffmpeg and Anthropic's Claude Code, if not already there
; Everything is downloaded from the official sources: python-build-standalone (via uv),
; PyPI, download.pytorch.org, Hugging Face, and winget.

Unicode true
ManifestDPIAware true
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define APPNAME "Briefing"
!define VERSION "1.0.0"
!define TORCH "2.7.1"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Briefing"

Name "${APPNAME}"
OutFile "Briefing-Setup.exe"
InstallDir "$LOCALAPPDATA\Briefing"
ShowInstDetails show
ShowUninstDetails show
BrandingText "${APPNAME} ${VERSION}"

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "FileDescription" "Briefing setup: researched audio briefings with Claude and Chatterbox"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "Open source"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"

Var APPDIR      ; Documents\Briefing
Var PY          ; the app's python.exe
Var WINGET
Var PROBLEMS    ; things to tell the user at the end

!define MUI_ABORTWARNING
!define MUI_ICON "${NSISDIR}\Contrib\Graphics\Icons\modern-install.ico"
!define MUI_UNICON "${NSISDIR}\Contrib\Graphics\Icons\modern-uninstall.ico"

!define MUI_WELCOMEPAGE_TITLE "Install Briefing"
!define MUI_WELCOMEPAGE_TEXT "Briefing turns a question into a researched, spoken audio briefing. Claude does the research on your Claude subscription; the voice runs on your own PC.$\r$\n$\r$\nYou need a paid Claude plan (Pro or Max), about 10 GB of free disk space, and ideally an NVIDIA graphics card.$\r$\n$\r$\nSetup downloads several GB and can take 15-30 minutes. If it stops, just run it again: it picks up where it left off."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES

!define MUI_FINISHPAGE_TITLE "Almost done: log in to Claude once"
!define MUI_FINISHPAGE_TEXT "Briefing is on your desktop.$\r$\n$\r$\nLast step: log in to Claude once. Click Finish with the box ticked. In the window that opens, choose a theme, pick your Claude account (subscription) and sign in in the browser. Then type /exit.$\r$\n$\r$\nLater: Start menu > Briefing > Log in to Claude."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Log in to Claude now (one time)"
!define MUI_FINISHPAGE_RUN_FUNCTION LoginClaude
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

; Run a command, show its output in the details window, leave the exit code in $0.
!macro Run CMD
  nsExec::ExecToLog `${CMD}`
  Pop $0
!macroend

!macro SetEnv NAME VALUE
  System::Call 'Kernel32::SetEnvironmentVariable(t "${NAME}", t "${VALUE}") i'
!macroend

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Briefing needs 64-bit Windows."
    Abort
  ${EndIf}
FunctionEnd

Function Fail
  ; $1 = what failed
  DetailPrint ""
  DetailPrint "Setup stopped: $1"
  MessageBox MB_ICONSTOP "Setup stopped: $1$\r$\n$\r$\nThis is usually a dropped internet connection. Run Briefing-Setup again: it continues where it stopped.$\r$\n$\r$\nIf it keeps failing, scroll through the details window for the error, or right-click in it and choose Copy Details To Clipboard."
  Abort
FunctionEnd

Section "Install"
  SetShellVarContext current
  StrCpy $APPDIR "$DOCUMENTS\Briefing"
  StrCpy $PY "$INSTDIR\env\Scripts\python.exe"
  StrCpy $PROBLEMS ""

  ; ---- 1. App files ---------------------------------------------------------
  DetailPrint "[1/6] Copying the app to $APPDIR"
  SetOutPath "$APPDIR"
  File "..\app.py"
  File "..\briefing.py"
  File "..\presets.example.toml"
  File "..\README.md"
  RMDir /r "$APPDIR\__pycache__"

  SetOutPath "$INSTDIR"
  File "uv.exe"
  File "lock-cpu.txt"
  File "lock-gpu-base.txt"
  File "gpu_check.py"
  File "prefetch_voice.py"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  ; uv keeps Python inside our own folder, and needs no cache (saves GBs of disk).
  !insertmacro SetEnv "UV_PYTHON_INSTALL_DIR" "$INSTDIR\python"
  !insertmacro SetEnv "UV_NO_CACHE" "1"
  !insertmacro SetEnv "PYTHONUTF8" "1"
  !insertmacro SetEnv "HF_HUB_DISABLE_SYMLINKS_WARNING" "1"

  ; ---- 2. Python 3.11 -------------------------------------------------------
  ${IfNot} ${FileExists} "$PY"
    DetailPrint "[2/6] Downloading Python 3.11"
    !insertmacro Run `"$INSTDIR\uv.exe" venv --clear --managed-python --python 3.11 "$INSTDIR\env"`
    ${If} $0 != 0
    ${OrIfNot} ${FileExists} "$PY"
      StrCpy $1 "could not set up Python."
      Call Fail
    ${EndIf}
  ${Else}
    DetailPrint "[2/6] Python is already set up"
  ${EndIf}

  ; ---- 3. Packages, with the right PyTorch for this PC ----------------------
  ; The lock files pin every package to a version tested together, so installs are repeatable.
  ${DisableX64FSRedirection}
  StrCpy $2 "cpu"
  ${If} ${FileExists} "$WINDIR\System32\nvidia-smi.exe"
  ${OrIf} ${FileExists} "$PROGRAMFILES64\NVIDIA Corporation\NVSMI\nvidia-smi.exe"
    StrCpy $2 "nvidia"
  ${EndIf}
  ${EnableX64FSRedirection}

  DetailPrint "[3/6] Installing Chatterbox and the app's packages (a few GB, this takes a while)"
  ${If} $2 == "nvidia"
    !insertmacro Run `"$INSTDIR\uv.exe" pip install --python "$PY" --no-deps -r "$INSTDIR\lock-gpu-base.txt"`
    ${If} $0 != 0
      StrCpy $1 "could not download the app's packages."
      Call Fail
    ${EndIf}

    DetailPrint "NVIDIA graphics card found: checking the GPU build of PyTorch"
    !insertmacro Run `"$PY" "$INSTDIR\gpu_check.py"`
    ${If} $0 != 0
      ; CUDA 12.8 build first (needed for RTX 50-series), then 12.6 for older cards, then CPU.
      DetailPrint "Installing the CUDA 12.8 build of PyTorch (about 3 GB)"
      !insertmacro Run `"$INSTDIR\uv.exe" pip install --python "$PY" --no-deps --reinstall-package torch --reinstall-package torchaudio torch==${TORCH} torchaudio==${TORCH} --index-url https://download.pytorch.org/whl/cu128`
      !insertmacro Run `"$PY" "$INSTDIR\gpu_check.py"`
    ${EndIf}
    ${If} $0 != 0
      DetailPrint "Trying the CUDA 12.6 build, for older graphics cards"
      !insertmacro Run `"$INSTDIR\uv.exe" pip install --python "$PY" --no-deps --reinstall-package torch --reinstall-package torchaudio torch==${TORCH} torchaudio==${TORCH} --index-url https://download.pytorch.org/whl/cu126`
      !insertmacro Run `"$PY" "$INSTDIR\gpu_check.py"`
    ${EndIf}
    ${If} $0 != 0
      DetailPrint "The graphics card can't be used: falling back to CPU (slower)"
      StrCpy $2 "cpu-fallback"
      StrCpy $PROBLEMS "$PROBLEMS$\r$\n- Your NVIDIA card couldn't be used, so the voice runs on the CPU (slow). Updating your graphics driver and running setup again usually fixes this."
    ${EndIf}
  ${EndIf}

  ${If} $2 == "cpu"
    !insertmacro Run `"$INSTDIR\uv.exe" pip install --python "$PY" --no-deps -r "$INSTDIR\lock-cpu.txt"`
  ${ElseIf} $2 == "cpu-fallback"
    ; replace the GPU build that didn't work with the regular one
    !insertmacro Run `"$INSTDIR\uv.exe" pip install --python "$PY" --no-deps --reinstall-package torch --reinstall-package torchaudio -r "$INSTDIR\lock-cpu.txt"`
  ${EndIf}
  ${If} $0 != 0
  ${AndIf} $2 != "nvidia"
    StrCpy $1 "could not download the app's packages."
    Call Fail
  ${EndIf}

  SetOutPath "$APPDIR"
  !insertmacro Run `"$PY" -c "import torch, chatterbox.tts, gradio, pypdf, docx, briefing; print('Packages OK')"`
  ${If} $0 != 0
    StrCpy $1 "the packages installed, but don't load."
    Call Fail
  ${EndIf}

  ; ---- 4. Voice model ---------------------------------------------------------
  DetailPrint "[4/6] Downloading the voice model (about 3 GB)"
  !insertmacro Run `"$PY" "$INSTDIR\prefetch_voice.py"`

  ; ---- 5. ffmpeg and Claude Code via winget ---------------------------------
  DetailPrint "[5/6] Checking ffmpeg and Claude Code"
  StrCpy $WINGET "$LOCALAPPDATA\Microsoft\WindowsApps\winget.exe"

  nsExec::Exec `"$WINDIR\System32\cmd.exe" /c where ffmpeg`
  Pop $0
  ${If} $0 != 0
  ${AndIfNot} ${FileExists} "$LOCALAPPDATA\Microsoft\WinGet\Links\ffmpeg.exe"
    ${If} ${FileExists} "$WINGET"
      DetailPrint "Installing ffmpeg (for MP3 files) with winget"
      !insertmacro Run `"$WINGET" install -e --id Gyan.FFmpeg --scope user --accept-source-agreements --accept-package-agreements --disable-interactivity`
    ${Else}
      StrCpy $0 1
    ${EndIf}
    ${If} $0 != 0
      StrCpy $PROBLEMS "$PROBLEMS$\r$\n- ffmpeg isn't installed, so briefings are saved as WAV instead of MP3. To fix: open Terminal and run  winget install Gyan.FFmpeg"
    ${EndIf}
  ${Else}
    DetailPrint "ffmpeg is already installed"
  ${EndIf}

  StrCpy $3 "no"
  nsExec::Exec `"$WINDIR\System32\cmd.exe" /c where claude`
  Pop $0
  ${If} $0 == 0
  ${OrIf} ${FileExists} "$PROFILE\.local\bin\claude.exe"
  ${OrIf} ${FileExists} "$LOCALAPPDATA\Microsoft\WinGet\Links\claude.exe"
  ${OrIf} ${FileExists} "$APPDATA\npm\claude.cmd"
    StrCpy $3 "yes"
  ${EndIf}
  ${If} $3 == "yes"
    DetailPrint "Claude Code is already installed"
  ${Else}
    ${If} ${FileExists} "$WINGET"
      DetailPrint "Installing Claude Code (Anthropic) with winget"
      !insertmacro Run `"$WINGET" install -e --id Anthropic.ClaudeCode --accept-source-agreements --accept-package-agreements --disable-interactivity`
    ${Else}
      StrCpy $0 1
    ${EndIf}
    ${If} $0 != 0
      StrCpy $PROBLEMS "$PROBLEMS$\r$\n- Claude Code couldn't be installed automatically. Open Terminal and run  winget install Anthropic.ClaudeCode  (or see claude.com/claude-code), then log in once by typing  claude"
    ${EndIf}
  ${EndIf}

  ; ---- 6. Shortcuts and uninstall entry ---------------------------------------
  DetailPrint "[6/6] Creating shortcuts"
  SetOutPath "$APPDIR"   ; becomes the shortcuts' working folder
  CreateShortCut "$DESKTOP\Briefing.lnk" "$INSTDIR\env\Scripts\pythonw.exe" `"$APPDIR\app.py"` "$WINDIR\System32\SndVol.exe" 0 SW_SHOWNORMAL "" "Researched audio briefings"
  CreateDirectory "$SMPROGRAMS\Briefing"
  CreateShortCut "$SMPROGRAMS\Briefing\Briefing.lnk" "$INSTDIR\env\Scripts\pythonw.exe" `"$APPDIR\app.py"` "$WINDIR\System32\SndVol.exe" 0 SW_SHOWNORMAL "" "Researched audio briefings"
  CreateShortCut "$SMPROGRAMS\Briefing\Log in to Claude.lnk" "$WINDIR\System32\cmd.exe" "/k claude"
  CreateShortCut "$SMPROGRAMS\Briefing\Briefing folder.lnk" "$APPDIR"
  CreateShortCut "$SMPROGRAMS\Briefing\Uninstall Briefing.lnk" "$INSTDIR\Uninstall.exe"

  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "Briefing"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "UninstallString" `"$INSTDIR\Uninstall.exe"`
  WriteRegStr HKCU "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayIcon" "$WINDIR\System32\SndVol.exe"
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoRepair" 1

  DetailPrint ""
  DetailPrint "Done. Your presets and briefings live in $APPDIR"
  ${If} $PROBLEMS != ""
    MessageBox MB_ICONEXCLAMATION "Briefing is installed, with one or more things to fix:$\r$\n$PROBLEMS"
  ${EndIf}
SectionEnd

Function LoginClaude
  ; winget just added Claude Code to PATH, but only new processes see that, so add it here too.
  ReadEnvStr $0 "PATH"
  !insertmacro SetEnv "PATH" "$LOCALAPPDATA\Microsoft\WinGet\Links;$PROFILE\.local\bin;$APPDATA\npm;$0"
  Exec `"$WINDIR\System32\cmd.exe" /k title Log in to Claude & echo Choose your theme, then log in with your Claude account (subscription) in the browser. & echo When you see Claude's prompt, type /exit and close this window. & echo. & claude`
FunctionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$DESKTOP\Briefing.lnk"
  RMDir /r "$SMPROGRAMS\Briefing"
  ; The app itself; your presets.toml and briefings stay in Documents\Briefing.
  Delete "$DOCUMENTS\Briefing\app.py"
  Delete "$DOCUMENTS\Briefing\briefing.py"
  Delete "$DOCUMENTS\Briefing\presets.example.toml"
  Delete "$DOCUMENTS\Briefing\README.md"
  Delete "$DOCUMENTS\Briefing\app.log"
  RMDir /r "$DOCUMENTS\Briefing\__pycache__"
  RMDir "$DOCUMENTS\Briefing"   ; only removed if nothing of yours is left in it
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTKEY}"
SectionEnd
