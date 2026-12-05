@echo off
rem AI speed check: double-click (uses Anaconda Python like Start.bat)
chcp 65001 > nul
cd /d "%~dp0.."
set "CONDA=%USERPROFILE%\anaconda3"
if not exist "%CONDA%\Scripts\activate.bat" set "CONDA=%ProgramData%\anaconda3"
if exist "%CONDA%\Scripts\activate.bat" call "%CONDA%\Scripts\activate.bat" "%CONDA%"
set PYTHONIOENCODING=utf-8
python tools\ai_speed.py %*
pause
