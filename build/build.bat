@echo off
REM ===========================================================================
REM  WebCast build script — produces dist\WebCast.exe (single portable exe).
REM
REM  Usage:
REM    build\build.bat            Full build: venv, deps, downloads, package.
REM    build\build.bat rebuild    Fast path: skip venv/deps/downloads, just
REM                               re-run PyInstaller (use after code changes).
REM
REM  Full-build steps:
REM    1. create/activate a venv
REM    2. install runtime + build requirements
REM    3. download Chrome for Testing into build\chrome-win64.zip
REM    4. ensure cloudflared.exe is present in build\
REM    5. run PyInstaller against build\webcast.spec
REM ===========================================================================
setlocal enabledelayedexpansion

REM Resolve project root (parent of this build\ directory).
set "BUILD_DIR=%~dp0"
pushd "%BUILD_DIR%.."
set "ROOT=%CD%"
popd

REM Detect "rebuild" fast-path mode.
set "MODE=full"
if /I "%~1"=="rebuild" set "MODE=rebuild"

echo.
echo === WebCast build (%MODE%) ===
echo Project root: %ROOT%
echo.

REM --- activate venv (must exist for rebuild) ------------------------------
if "%MODE%"=="rebuild" (
    if not exist "%ROOT%\.venv\Scripts\activate.bat" (
        echo ERROR: no .venv found. Run a full build first: build\build.bat
        goto :fail
    )
    call "%ROOT%\.venv\Scripts\activate.bat" || goto :fail
    if not exist "%BUILD_DIR%chrome-win64.zip" (
        echo WARNING: build\chrome-win64.zip missing — the exe will not bundle Chromium.
    )
    goto :package
)

REM --- 1. venv --------------------------------------------------------------
if not exist "%ROOT%\.venv" (
    echo [1/5] Creating virtual environment...
    python -m venv "%ROOT%\.venv" || goto :fail
) else (
    echo [1/5] Using existing virtual environment.
)
call "%ROOT%\.venv\Scripts\activate.bat" || goto :fail

REM --- 2. dependencies -----------------------------------------------------
echo [2/5] Installing requirements...
python -m pip install --upgrade pip || goto :fail
python -m pip install -r "%ROOT%\requirements.txt" || goto :fail
python -m pip install pyinstaller || goto :fail

REM --- 3. Chromium ---------------------------------------------------------
echo [3/5] Fetching Chrome for Testing...
python "%BUILD_DIR%fetch_chromium.py" || goto :fail

REM --- 4. cloudflared ------------------------------------------------------
if not exist "%BUILD_DIR%cloudflared.exe" (
    echo [4/5] Downloading cloudflared.exe...
    powershell -NoProfile -Command ^
        "Invoke-WebRequest -Uri 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile '%BUILD_DIR%cloudflared.exe'" || goto :fail
) else (
    echo [4/5] cloudflared.exe already present.
)

:package
REM --- 5. package ----------------------------------------------------------
echo [5/5] Cleaning previous output and running PyInstaller...
if exist "%ROOT%\dist\WebCast.exe" del /q "%ROOT%\dist\WebCast.exe"
pyinstaller --noconfirm --clean "%BUILD_DIR%webcast.spec" --distpath "%ROOT%\dist" --workpath "%ROOT%\build\_work" || goto :fail

if not exist "%ROOT%\dist\WebCast.exe" (
    echo *** PyInstaller finished but dist\WebCast.exe was not produced. ***
    goto :fail
)

echo.
echo === BUILD COMPLETE ===
echo Output: %ROOT%\dist\WebCast.exe
echo (Expect ~120-180 MB — Chromium is bundled inside.)
echo.
goto :eof

:fail
echo.
echo *** BUILD FAILED (see messages above) ***
exit /b 1
