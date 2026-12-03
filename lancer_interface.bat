@echo off
rem ============================================================================
rem  Lance l'interface graphique de projet_yes.
rem
rem  pythonw.exe (et non python.exe) : c'est l'interpreteur sans console, sinon
rem  une fenetre noire reste ouverte derriere l'interface pendant tout le temps
rem  d'utilisation.
rem
rem  Le script se place dans son propre dossier (%~dp0), donc il fonctionne
rem  depuis un raccourci place n'importe ou.
rem ============================================================================
cd /d "%~dp0"

rem 1. pythonw du PATH, s'il y est.
where pythonw.exe >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw.exe run.py gui
    exit /b 0
)

rem 2. Sinon, l'installation utilisateur habituelle sous Windows.
set "PYW=%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" run.py gui
    exit /b 0
)
set "PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" run.py gui
    exit /b 0
)

rem 3. Introuvable : on garde la console ouverte pour que le message se lise.
echo.
echo   Python 3.11 ou plus recent est introuvable.
echo.
echo   Installez-le depuis https://www.python.org en cochant "Add to PATH",
echo   ou corrigez le chemin dans ce fichier (lancer_interface.bat).
echo.
pause
exit /b 1
