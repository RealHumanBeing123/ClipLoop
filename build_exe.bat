@echo off
rem Builds ClipLoop.exe (a normal Windows program) into the "dist\ClipLoop" folder.
rem Takes a few minutes the first time. The program carries its own copy of FFmpeg.
setlocal
cd /d "%~dp0"
call make_env.bat
if errorlevel 1 (
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller
if errorlevel 1 (
  echo Installing failed.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --name ClipLoop --collect-all imageio_ffmpeg --exclude-module pkg_resources run.py
if errorlevel 1 (
  echo Build failed.
  pause
  exit /b 1
)
echo.
echo Done. Open dist\ClipLoop\ClipLoop.exe  (you can copy the whole ClipLoop folder anywhere).
pause
