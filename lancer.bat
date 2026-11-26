@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto dependencies
where py >nul 2>nul
if errorlevel 1 goto usepython
py -3 -m venv .venv
goto checkvenv
:usepython
python -m venv .venv
:checkvenv
if not exist ".venv\Scripts\python.exe" goto failure
:dependencies
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failure
echo.
echo EcoTrajets demarre. Gardez cette fenetre ouverte.
echo Pour arreter : Ctrl+C. Adresse : http://localhost:8501
".venv\Scripts\python.exe" -m streamlit run app.py
goto end
:failure
echo.
echo Le lancement a echoue. Verifiez que Python 3.11 ou plus recent est installe.
echo Vous pouvez transmettre le message d'erreur sans vos cles personnelles.
pause
:end
endlocal
