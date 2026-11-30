@echo off
rem Chess Tutor: double-click to start
cd /d "%~dp0"
set "CONDA=%USERPROFILE%\anaconda3"
if not exist "%CONDA%\Scripts\activate.bat" set "CONDA=%ProgramData%\anaconda3"
if exist "%CONDA%\Scripts\activate.bat" call "%CONDA%\Scripts\activate.bat" "%CONDA%"
python -m chess_tutor
if errorlevel 1 pause
