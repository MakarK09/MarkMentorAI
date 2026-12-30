@echo off
rem Start on Windows.bat: double-click to set up (first time) and open the app.
rem It does the same steps as "Start on Mac.command"; see the notes there.
setlocal
title Business Marker
cd /d "%~dp0"
if not defined OLLAMA_MODEL set "OLLAMA_MODEL=qwen3:4b"
set "UV_VERSION=0.14.0"
set "TOOLS=%~dp0.tools"
set "UV_PYTHON_INSTALL_DIR=%TOOLS%\python"
set "UV_CACHE_DIR=%TOOLS%\cache"
set "PYTHON=%TOOLS%\venv\Scripts\python.exe"

echo.
echo   BUSINESS MARKER
echo   Keep this window open while you use the app.
echo.

if not exist "requirements.txt" (
  set "PROBLEM=The ZIP file is not unzipped yet. Right-click it, choose Extract All, then open the new folder and start this file from there."
  goto stop
)

rem --- 1. Ollama ---------------------------------------------------------------
set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not exist "%OLLAMA%" for /f "delims=" %%i in ('where ollama 2^>nul') do set "OLLAMA=%%i"
if not exist "%OLLAMA%" (
  start "" "https://ollama.com/download"
  set "PROBLEM=Ollama is not installed yet. Install it from https://ollama.com/download, then start this file again."
  goto stop
)
"%OLLAMA%" list >nul 2>&1 && goto ollama_ready
echo   Starting Ollama...
start "Ollama" /min "%OLLAMA%" serve
set TRIES=0
:wait_ollama
ping -n 2 127.0.0.1 >nul
"%OLLAMA%" list >nul 2>&1 && goto ollama_ready
set /a TRIES+=1
if %TRIES% lss 45 goto wait_ollama
set "PROBLEM=Ollama did not start. Open Ollama from the Start menu, then start this file again."
goto stop
:ollama_ready
echo   [1 of 3] Ollama is ready.

rem --- 2. Python and packages (again only if requirements.txt changes) ---------
rem The x86_64 Python also runs on Arm laptops, where one package has no Arm build.
fc /b requirements.txt "%TOOLS%\installed.txt" >nul 2>&1 && goto app_ready
echo   [2 of 3] Preparing the app. This happens once and needs internet...
if not exist "%TOOLS%" mkdir "%TOOLS%"
if exist "%TOOLS%\uv.exe" goto have_uv
set "UV_UNMANAGED_INSTALL=%TOOLS%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/%UV_VERSION%/install.ps1 | iex" >nul 2>&1
if exist "%TOOLS%\uv.exe" goto have_uv
set "PROBLEM=The setup tool could not be downloaded. Check your internet connection, then start this file again."
goto stop
:have_uv
set "PROBLEM=The app could not be prepared. Check your internet connection, then start this file again."
"%TOOLS%\uv.exe" venv --clear --quiet --managed-python --python cpython-3.12-windows-x86_64 "%TOOLS%\venv" || goto stop
"%TOOLS%\uv.exe" pip install --python "%PYTHON%" -r requirements.txt || goto stop
copy /y requirements.txt "%TOOLS%\installed.txt" >nul
:app_ready
echo   [2 of 3] The app is ready.

rem --- 3. The AI model ---------------------------------------------------------
"%OLLAMA%" show %OLLAMA_MODEL% >nul 2>&1 && goto model_ready
echo   [3 of 3] Downloading the AI model (about 2.5 GB). This happens once...
set "PROBLEM=The AI model did not finish downloading. Start this file again to continue where it stopped."
"%OLLAMA%" pull %OLLAMA_MODEL% || goto stop
:model_ready
echo   [3 of 3] The AI model is ready.

rem --- 4. Open the app ---------------------------------------------------------
echo.
echo   Opening Business Marker in your browser...
echo   To stop the app, close this window.
echo.
set "PROBLEM=The app closed unexpectedly. Start this file again. If it keeps happening, copy the text above when you ask for help."
"%PYTHON%" -m streamlit run src/app.py --server.address=localhost --server.showEmailPrompt=false || goto stop
exit /b 0

:stop
echo.
echo   STOPPED: %PROBLEM%
echo.
pause
exit /b 1
