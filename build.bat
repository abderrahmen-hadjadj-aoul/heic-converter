@echo off
setlocal
rem Construit dist\HeicConverter.exe (un seul fichier, sans installation).
rem A lancer sous Windows, depuis n'importe quel dossier.
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto venv_ok

set "PYEXE="
where py >nul 2>nul && set "PYEXE=py -3"
if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYEXE (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE (
    echo Python 3.11+ introuvable. Installez-le depuis https://www.python.org/downloads/
    echo ou avec : winget install Python.Python.3.12
    exit /b 1
)
echo Creation de l'environnement virtuel avec %PYEXE% ...
%PYEXE% -m venv .venv || exit /b 1

:venv_ok
echo Installation des dependances...
".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || exit /b 1

echo Compilation avec PyInstaller...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name HeicConverter ^
    --collect-all pillow_heif ^
    --exclude-module numpy ^
    src\heic_converter.py || exit /b 1

echo.
echo OK : dist\HeicConverter.exe
endlocal
