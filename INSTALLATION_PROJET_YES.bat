@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
title Projet YES - Installation

rem ---------------------------------------------------------------------
rem Installe tout ce dont Projet YES a besoin sur un PC Windows neuf :
rem   - Python 3.12 64 bits (moteur ADMET-AI)
rem   - Python 3.8 64 bits  (moteur AgeXtend)
rem   - Open Babel          (lecture des fichiers de structure)
rem   - les dependances Python des deux moteurs : depuis offline_wheels si
rem     ce dossier est present, sinon depuis Internet (cas d'un clone Git)
rem Tout s'installe pour l'utilisateur courant : aucun droit
rem administrateur n'est necessaire.
rem ---------------------------------------------------------------------

set "RACINE=%~dp0"
set "INSTALLATEURS=%RACINE%installateurs"
set "MOTEURS=%RACINE%Module"
set "AGE_ROOT=%MOTEURS%\AgeXtendRuntime"
set "AGE_PYTHON=%AGE_ROOT%\.venv\Scripts\python.exe"
set "ADMET_ROOT=%MOTEURS%\admet_ai-main"
set "ADMET_PYTHON=%ADMET_ROOT%\.venv\Scripts\python.exe"
set "OBABEL_DIR=%RACINE%OpenBabel"
set "JOURNAUX=%RACINE%Journaux"
set "JOURNAL=%JOURNAUX%\installation.log"
set "MODE_HORS_LIGNE="
set "URL_PY312=https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"
set "URL_PY38=https://www.python.org/ftp/python/3.8.10/python-3.8.10-amd64.exe"
set "URL_OBABEL=https://github.com/openbabel/openbabel/releases/download/openbabel-3-1-1/OpenBabel-3.1.1-x64.exe"
set "PY312="
set "PY38="

echo ==============================================
echo    Projet YES - Installation complete
echo ==============================================
echo.
echo Journal detaille : "%JOURNAL%"
echo Cette operation peut durer plusieurs minutes.
echo.
if not exist "%JOURNAUX%" mkdir "%JOURNAUX%"
echo Installation Projet YES du %DATE% %TIME%> "%JOURNAL%"

echo [1/6] Verification du contenu du dossier...
call :verifier_paquet
if errorlevel 1 goto echec

echo [2/6] Python 3.12 (moteur ADMET-AI)...
call :assurer_python "3.12" "python-3.12*.exe" "Python312" "Include_launcher=1 InstallLauncherAllUsers=0" "%URL_PY312%"
if errorlevel 1 goto echec
set "PY312=!PYTHON_TROUVE!"

echo [3/6] Python 3.8 (moteur AgeXtend)...
call :assurer_python "3.8" "python-3.8*.exe" "Python38" "Include_launcher=0" "%URL_PY38%"
if errorlevel 1 goto echec
set "PY38=!PYTHON_TROUVE!"

echo [4/6] Open Babel (lecture des fichiers de structure)...
call :assurer_openbabel
if errorlevel 1 goto echec

echo [5/6] Environnement AgeXtend...
call :installer_agextend
if errorlevel 1 goto echec

echo [6/6] Environnement ADMET-AI...
call :installer_admet
if errorlevel 1 goto echec

echo.
echo ==============================================
echo    Installation terminee avec succes
echo ==============================================
echo.
echo Lancez le programme avec LANCER_PROJET_YES.bat.
echo.
pause
exit /b 0


rem =====================================================================
rem Sous-programmes
rem =====================================================================

:verifier_paquet
if not exist "%AGE_ROOT%\AgeXtend\Predictor.py" (
    call :erreur "Le runtime AgeXtend est absent de Module\AgeXtendRuntime."
    exit /b 1
)
if not exist "%AGE_ROOT%\vendor\signaturizer\__init__.py" (
    call :erreur "Le runtime Signaturizer est absent de Module\AgeXtendRuntime\vendor."
    exit /b 1
)
if not exist "%ADMET_ROOT%\pyproject.toml" (
    call :erreur "Le code source ADMET-AI est absent de Module\admet_ai-main."
    exit /b 1
)
rem Les roues hors ligne sont optionnelles : un clone Git ne les contient
rem pas, et les dependances sont alors prises sur Internet.
set "MODE_HORS_LIGNE="
if exist "%RACINE%offline_wheels\agextend_py38\*.whl" (
    if exist "%RACINE%offline_wheels\admet_py312\*.whl" set "MODE_HORS_LIGNE=1"
)
if not exist "%RACINE%offline_wheels\offline_requirements_agextend_py38.txt" (
    call :erreur "Le fichier offline_wheels\offline_requirements_agextend_py38.txt est absent."
    exit /b 1
)
if not exist "%RACINE%offline_wheels\offline_requirements_admet_py312.txt" (
    call :erreur "Le fichier offline_wheels\offline_requirements_admet_py312.txt est absent."
    exit /b 1
)
if defined MODE_HORS_LIGNE (
    echo       Dossier complet, dependances disponibles hors ligne.
) else (
    echo       Dossier complet. Les dependances seront telechargees :
    echo       une connexion Internet est necessaire.
)
exit /b 0


rem call :assurer_python <version> <masque installateur> <dossier> <options>
:assurer_python
set "VERSION=%~1"
set "MASQUE=%~2"
set "DOSSIER=%~3"
set "OPTIONS=%~4"
set "URL=%~5"
set "PYTHON_TROUVE="

call :tester_python "%VERSION%"
if not errorlevel 1 (
    echo       Python %VERSION% 64 bits deja installe.
    exit /b 0
)

set "INSTALLEUR="
if exist "%INSTALLATEURS%\%MASQUE%" (
    for %%F in ("%INSTALLATEURS%\%MASQUE%") do set "INSTALLEUR=%%~fF"
)
if not defined INSTALLEUR (
    rem Aucun installateur fourni : on le prend sur python.org.
    echo       Telechargement de Python %VERSION% depuis python.org...
    if not exist "%INSTALLATEURS%" mkdir "%INSTALLATEURS%"
    for %%N in ("%URL%") do set "CIBLE=%INSTALLATEURS%\%%~nxN"
    call :telecharger "%URL%" "!CIBLE!"
    if errorlevel 1 (
        call :erreur "Python %VERSION% 64 bits est absent et son telechargement a echoue."
        call :erreur "Installez-le depuis %URL%"
        exit /b 1
    )
    set "INSTALLEUR=!CIBLE!"
)

echo       Installation de Python %VERSION% en cours...
echo --- Installation Python %VERSION% : !INSTALLEUR!>> "%JOURNAL%"
start /wait "" "!INSTALLEUR!" /quiet InstallAllUsers=0 PrependPath=0 Include_test=0 %OPTIONS% >> "%JOURNAL%" 2>&1

call :tester_python "%VERSION%"
if not errorlevel 1 (
    echo       Python %VERSION% installe.
    exit /b 0
)
call :erreur "Python %VERSION% n'a pas pu etre installe. Voir le journal."
exit /b 1


rem call :tester_python <version> ; renseigne PYTHON_TROUVE
:tester_python
set "PYTHON_TROUVE="
py -%~1 -c "import struct,sys;sys.exit(0 if struct.calcsize('P')==8 else 1)" >> "%JOURNAL%" 2>&1
if not errorlevel 1 (
    set "PYTHON_TROUVE=py -%~1"
    exit /b 0
)
rem Repli : installation pour l'utilisateur courant, sans lanceur py.
set "CANDIDAT=%LOCALAPPDATA%\Programs\Python\%DOSSIER%\python.exe"
if exist "!CANDIDAT!" (
    "!CANDIDAT!" -c "import struct,sys;sys.exit(0 if struct.calcsize('P')==8 else 1)" >> "%JOURNAL%" 2>&1
    if not errorlevel 1 (
        set PYTHON_TROUVE="!CANDIDAT!"
        exit /b 0
    )
)
exit /b 1


:assurer_openbabel
if exist "%OBABEL_DIR%\obabel.exe" (
    echo       Open Babel deja installe dans le dossier du projet.
    exit /b 0
)
where obabel >> "%JOURNAL%" 2>&1
if not errorlevel 1 (
    echo       Open Babel deja present sur ce PC.
    exit /b 0
)
set "OBABEL_SYSTEME="
for /d %%D in ("%ProgramFiles%\OpenBabel*") do (
    if exist "%%~fD\obabel.exe" set "OBABEL_SYSTEME=1"
)
if defined OBABEL_SYSTEME (
    echo       Open Babel deja installe dans Program Files.
    exit /b 0
)

set "INSTALLEUR="
if exist "%INSTALLATEURS%\OpenBabel*.exe" (
    for %%F in ("%INSTALLATEURS%\OpenBabel*.exe") do set "INSTALLEUR=%%~fF"
)
if not defined INSTALLEUR (
    rem Aucun installateur fourni : on le prend sur le depot officiel.
    echo       Telechargement d'Open Babel...
    if not exist "%INSTALLATEURS%" mkdir "%INSTALLATEURS%"
    set "CIBLE=%INSTALLATEURS%\OpenBabel-3.1.1-x64.exe"
    call :telecharger "%URL_OBABEL%" "!CIBLE!"
    if errorlevel 1 (
        call :erreur "Open Babel est absent et son telechargement a echoue."
        call :erreur "Installez-le depuis %URL_OBABEL%"
        exit /b 1
    )
    set "INSTALLEUR=!CIBLE!"
)

echo       Installation d'Open Babel en cours...
echo --- Installation Open Babel : !INSTALLEUR!>> "%JOURNAL%"
rem /S : silencieux, /D : dossier de destination, sans guillemets et en dernier.
start /wait "" "!INSTALLEUR!" /S /D=%OBABEL_DIR%
if exist "%OBABEL_DIR%\obabel.exe" (
    echo       Open Babel installe dans le dossier du projet.
    exit /b 0
)
call :erreur "Open Babel n'a pas pu etre installe dans %OBABEL_DIR%."
exit /b 1


rem call :telecharger <url> <fichier> ; renvoie 1 en cas d'echec
:telecharger
set "T_URL=%~1"
set "T_FICHIER=%~2"
echo --- Telechargement : %T_URL%>> "%JOURNAL%"
where curl >nul 2>&1
if errorlevel 1 (
    call :erreur "curl est introuvable sur ce PC : telechargement impossible."
    exit /b 1
)
curl -L --fail --silent --show-error --output "%T_FICHIER%" "%T_URL%" >> "%JOURNAL%" 2>&1
if errorlevel 1 (
    if exist "%T_FICHIER%" del "%T_FICHIER%"
    exit /b 1
)
if not exist "%T_FICHIER%" exit /b 1
exit /b 0


:installer_agextend
if not exist "%AGE_PYTHON%" (
    echo       Creation de l'environnement AgeXtend...
    %PY38% -m venv "%AGE_ROOT%\.venv" >> "%JOURNAL%" 2>&1
    if errorlevel 1 (
        call :erreur "Echec de creation de l'environnement AgeXtend."
        exit /b 1
    )
)
if defined MODE_HORS_LIGNE (
    echo       Installation des dependances AgeXtend hors ligne...
    "%AGE_PYTHON%" -m pip install --disable-pip-version-check --no-index --no-cache-dir --find-links="%RACINE%offline_wheels\agextend_py38" --requirement "%RACINE%offline_wheels\offline_requirements_agextend_py38.txt" >> "%JOURNAL%" 2>&1
) else (
    echo       Telechargement des dependances AgeXtend ^(environ 500 Mo^)...
    "%AGE_PYTHON%" -m pip install --disable-pip-version-check --no-cache-dir --requirement "%RACINE%offline_wheels\offline_requirements_agextend_py38.txt" >> "%JOURNAL%" 2>&1
)
if errorlevel 1 (
    call :erreur "Echec d'installation des dependances AgeXtend."
    exit /b 1
)
"%AGE_PYTHON%" -c "from pathlib import Path; import sys; Path(sys.argv[1]).write_text(sys.argv[2], encoding='utf-8')" "%AGE_ROOT%\.venv\Lib\site-packages\agextend_vendor.pth" "%AGE_ROOT%\vendor" >> "%JOURNAL%" 2>&1
if errorlevel 1 (
    call :erreur "Echec de configuration du runtime Signaturizer."
    exit /b 1
)
"%AGE_PYTHON%" -c "import signaturizer, tensorflow, rdkit, sklearn, xgboost; assert signaturizer.__version__ == '1.1.11'" >> "%JOURNAL%" 2>&1
if errorlevel 1 (
    call :erreur "Les dependances AgeXtend n'ont pas pu etre importees."
    exit /b 1
)
"%AGE_PYTHON%" -m pip check >> "%JOURNAL%" 2>&1
if errorlevel 1 (
    call :erreur "Des dependances AgeXtend sont incompatibles entre elles."
    exit /b 1
)
echo       Environnement AgeXtend pret.
exit /b 0


:installer_admet
if not exist "%ADMET_PYTHON%" (
    echo       Creation de l'environnement ADMET-AI...
    %PY312% -m venv "%ADMET_ROOT%\.venv" >> "%JOURNAL%" 2>&1
    if errorlevel 1 (
        call :erreur "Echec de creation de l'environnement ADMET-AI."
        exit /b 1
    )
)
if defined MODE_HORS_LIGNE (
    echo       Installation des dependances ADMET-AI hors ligne...
    "%ADMET_PYTHON%" -m pip install --disable-pip-version-check --no-index --no-cache-dir --find-links="%RACINE%offline_wheels\admet_py312" --requirement "%RACINE%offline_wheels\offline_requirements_admet_py312.txt" >> "%JOURNAL%" 2>&1
) else (
    echo       Telechargement des dependances ADMET-AI ^(environ 300 Mo^)...
    "%ADMET_PYTHON%" -m pip install --disable-pip-version-check --no-cache-dir --requirement "%RACINE%offline_wheels\offline_requirements_admet_py312.txt" >> "%JOURNAL%" 2>&1
)
if errorlevel 1 (
    call :erreur "Echec d'installation des dependances ADMET-AI."
    exit /b 1
)
if defined MODE_HORS_LIGNE (
    "%ADMET_PYTHON%" -m pip install --disable-pip-version-check --no-index --no-deps --no-cache-dir --find-links="%RACINE%offline_wheels\admet_py312" admet_ai >> "%JOURNAL%" 2>&1
) else (
    rem Le paquet publie embarque les poids des modeles, que les sources du
    rem depot ne contiennent pas : on l'installe donc depuis PyPI.
    "%ADMET_PYTHON%" -m pip install --disable-pip-version-check --no-deps --no-cache-dir "admet_ai==2.0.1" >> "%JOURNAL%" 2>&1
)
if errorlevel 1 (
    call :erreur "Echec d'installation du paquet ADMET-AI."
    exit /b 1
)
"%ADMET_PYTHON%" -c "import admet_ai, chemprop, torch, rdkit" >> "%JOURNAL%" 2>&1
if errorlevel 1 (
    call :erreur "Les dependances ADMET-AI n'ont pas pu etre importees."
    exit /b 1
)
if not exist "%ADMET_ROOT%\.venv\Scripts\admet_predict.exe" (
    call :erreur "La commande admet_predict est absente apres l'installation."
    exit /b 1
)
"%ADMET_PYTHON%" -m pip check >> "%JOURNAL%" 2>&1
if errorlevel 1 (
    call :erreur "Des dependances ADMET-AI sont incompatibles entre elles."
    exit /b 1
)
echo       Environnement ADMET-AI pret.
exit /b 0


:erreur
echo.
echo    ERREUR : %~1
echo ERREUR : %~1>> "%JOURNAL%"
exit /b 0


:echec
echo.
echo ==============================================
echo    Installation interrompue
echo ==============================================
echo.
echo Le message ci-dessus indique la cause.
echo Journal complet : "%JOURNAL%"
echo.
pause
exit /b 1
