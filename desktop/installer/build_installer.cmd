@echo off
rem Builds dist\GTrack\ with PyInstaller, then installer_output\G-Track-Desktop_Setup_v<version>.exe
cd /d "%~dp0.."
.venv\Scripts\pyinstaller --noconfirm GTrackDesktop.spec || exit /b 1
"%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" installer\GTrack.iss || exit /b 1
