@echo off
REM ============================================================
REM  SEO Audit Toolkit - double-click this file to start the tool
REM  Keep this file in the same folder as Sitemap_to_URL_and_Title_Generator.py
REM ============================================================
title SEO Audit Toolkit
cd /d "%~dp0"

REM ---- find Python (python or the py launcher)
set "PY="
python --version >nul 2>nul && set "PY=python"
if not defined PY (
    py -3 --version >nul 2>nul && set "PY=py -3"
)
if not defined PY (
    echo.
    echo  Python is not installed on this computer.
    echo  Install it from https://www.python.org/downloads/  and tick "Add python.exe to PATH".
    echo  Then double-click this file again.
    echo.
    pause
    exit /b
)

REM ---- first run: make a private Python folder (.venv) for the tool
if not exist ".venv\Scripts\python.exe" (
    echo.
    echo  First start: setting up the tool. This takes 2 to 5 minutes, only once.
    echo.
    %PY% -m venv .venv
    if errorlevel 1 (
        echo  Could not set up Python for the tool. Please send a screenshot of this window.
        pause
        exit /b
    )
)

REM ---- install or update the packages when requirements.txt is new or has changed
fc /b "requirements.txt" ".venv\installed-requirements.txt" >nul 2>nul
if errorlevel 1 (
    echo  Installing the packages the tool needs...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo  The packages could not be installed. Check your internet connection and try again.
        pause
        exit /b
    )
    copy /y "requirements.txt" ".venv\installed-requirements.txt" >nul
)

echo.
echo  ============================================================
echo   SEO Audit Toolkit is starting. It opens in your browser.
echo   If it does not, open  http://localhost:8501
echo   Keep this window open while you use the tool.
echo   To stop the tool, close this window.
echo  ============================================================
echo.
".venv\Scripts\python.exe" -m streamlit run Sitemap_to_URL_and_Title_Generator.py --server.headless false --browser.gatherUsageStats false
pause
