@echo off
setlocal
set "RSM_PYTHON=%~dp0.venv\Scripts\python.exe"
set "RSM_WINDOW=%~dp0.venv\Scripts\pythonw.exe"
set "RSM_FOUND="
for /f "delims=" %%P in ('%SystemRoot%\System32\where.exe $PATH:python 2^>nul') do if not defined RSM_FOUND set "RSM_FOUND=%%P"
if not exist "%RSM_WINDOW%" goto not_ready
rem pythonw.exe shows no error, so check the environment first.
"%RSM_PYTHON%" -I -c "" >nul 2>&1
if not "%ERRORLEVEL%"=="0" goto broken

if "%~1"=="" goto no_file
start "" "%RSM_WINDOW%" -I -X utf8 -m retro_sound_master.gui "%~f1"
goto started

:no_file
start "" "%RSM_WINDOW%" -I -X utf8 -m retro_sound_master.gui

:started
if defined RSM_FOUND exit /b 0
call :show_python
pause
exit /b 0

:not_ready
call :show_python
echo Run setup.bat first.
pause
exit /b 4

:broken
call :show_python
echo The Python used to create .venv was not found. Run setup.bat again.
pause
exit /b 4

:show_python
if defined RSM_FOUND echo Python on PATH: "%RSM_FOUND%"
if not defined RSM_FOUND echo WARNING: Python was not found on PATH.
exit /b 0
