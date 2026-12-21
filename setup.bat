@echo off
setlocal
rem Use the first Python on PATH. Do not write its location here.
set "RSM_FOUND="
for /f "delims=" %%P in ('%SystemRoot%\System32\where.exe $PATH:python 2^>nul') do if not defined RSM_FOUND set "RSM_FOUND=%%P"
if not defined RSM_FOUND goto not_found
echo Python on PATH: "%RSM_FOUND%"

call "%RSM_FOUND%" -I -c "import sys" >nul 2>&1
if not "%ERRORLEVEL%"=="0" goto not_runnable
call "%RSM_FOUND%" -I -c "import sys; print('Python in use:', sys.version.split()[0], sys.executable)"
call "%RSM_FOUND%" -I -c "import sys; sys.exit(sys.version_info < (3, 12))"
if not "%ERRORLEVEL%"=="0" goto too_old

call "%RSM_FOUND%" "%~dp0tools\setup_env.py" %*
exit /b %ERRORLEVEL%

:not_found
echo WARNING: Python was not found on PATH.
echo Python 3.12 or later is required. Install it from https://www.python.org/, add it to PATH, and run setup.bat again.
exit /b 1

:not_runnable
echo WARNING: Python on PATH could not be started.
echo Python 3.12 or later is required. Install it from https://www.python.org/, add it to PATH, and run setup.bat again.
exit /b 1

:too_old
echo WARNING: Python on PATH is too old.
echo Python 3.12 or later is required. Install it from https://www.python.org/, add it to PATH, and run setup.bat again.
exit /b 1
