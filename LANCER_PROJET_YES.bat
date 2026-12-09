@echo off
setlocal
cd /d "%~dp0"
title Projet YES

rem ---------------------------------------------------------------------
rem Ouvre l'interface Projet YES. L'installation doit avoir ete faite une
rem fois avec INSTALLATION_PROJET_YES.bat.
rem ---------------------------------------------------------------------

set "PYTHON=%~dp0Module\AgeXtendRuntime\.venv\Scripts\python.exe"

rem Open Babel installe dans le dossier du projet : on l'indique au programme.
if exist "%~dp0OpenBabel\obabel.exe" set "OBABEL_EXE=%~dp0OpenBabel\obabel.exe"

if not exist "%PYTHON%" (
    echo.
    echo    Projet YES n'est pas encore installe sur ce PC.
    echo    Lancez d'abord INSTALLATION_PROJET_YES.bat, puis reessayez.
    echo.
    pause
    exit /b 1
)

"%PYTHON%" "%~dp0Interface\Interface.py"
if errorlevel 1 (
    echo.
    echo    Le programme s'est arrete sur une erreur.
    echo    Le detail se trouve dans le dossier Journaux.
    echo.
    pause
)
exit /b %errorlevel%
