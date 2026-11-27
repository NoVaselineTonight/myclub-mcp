@echo off
rem myclub-mcp installer for Windows. Double-click it, or run it from a terminal.
rem It installs into %LOCALAPPDATA%\myclub-mcp, asks for your myClub login, and adds the server to Claude desktop.
setlocal
set "TARGET=%LOCALAPPDATA%\myclub-mcp"
if not "%MYCLUB_MCP_INSTALL_DIR%"=="" set "TARGET=%MYCLUB_MCP_INSTALL_DIR%"
set "VENVPY=%TARGET%\venv\Scripts\python.exe"

rem A Python of 3.11 or newer: the py launcher first, then python on PATH.
set "NEWENOUGH=import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
set "PY="
py -3 -c "%NEWENOUGH%" >nul 2>nul && set "PY=py -3"
if "%PY%"=="" python -c "%NEWENOUGH%" >nul 2>nul && set "PY=python"
if "%PY%"=="" goto :nopython

rem Python from the Microsoft Store keeps what it writes under AppData in a private place
rem that Claude cannot see, so an install made with it would never show up in Claude.
%PY% -c "import sys; raise SystemExit(1 if 'WindowsApps' in sys.base_prefix else 0)"
if errorlevel 1 goto :storepython

rem What to install: the .whl next to this file (the release zip), or, when there is none,
rem this folder itself (the source as downloaded from GitHub with Code, Download ZIP).
set "PACKAGE="
for %%W in ("%~dp0myclub_mcp-*.whl") do set "PACKAGE=%%~fW"
if "%PACKAGE%"=="" if exist "%~dp0pyproject.toml" for %%D in ("%~dp0.") do set "PACKAGE=%%~fD"
if "%PACKAGE%"=="" goto :notunzipped

echo Installing into %TARGET% ...
if exist "%VENVPY%" echo An earlier install was found and is being updated. If Claude desktop is open, quit it first.
%PY% -m venv "%TARGET%\venv"
if errorlevel 1 goto :failed
"%VENVPY%" -m pip install --quiet --upgrade pip
"%VENVPY%" -m pip install --quiet --upgrade "%PACKAGE%"
if errorlevel 1 goto :nodownload
rem The same version number can carry newer code: always replace the program itself.
"%VENVPY%" -m pip install --quiet --force-reinstall --no-deps "%PACKAGE%"
if errorlevel 1 goto :failed

rem Shortcuts for later, so nobody has to type a command.
> "%TARGET%\login.cmd" echo @echo off
>>"%TARGET%\login.cmd" echo "%%~dp0venv\Scripts\python.exe" -m myclub_mcp login
>>"%TARGET%\login.cmd" echo pause
> "%TARGET%\logout.cmd" echo @echo off
>>"%TARGET%\logout.cmd" echo "%%~dp0venv\Scripts\python.exe" -m myclub_mcp logout
>>"%TARGET%\logout.cmd" echo pause
> "%TARGET%\uninstall.cmd" echo @echo off
>>"%TARGET%\uninstall.cmd" echo "%%~dp0venv\Scripts\python.exe" -m myclub_mcp logout
>>"%TARGET%\uninstall.cmd" echo "%%~dp0venv\Scripts\python.exe" -m myclub_mcp connect --remove
>>"%TARGET%\uninstall.cmd" echo if exist "%%APPDATA%%\myclub-mcp" rmdir /s /q "%%APPDATA%%\myclub-mcp"
>>"%TARGET%\uninstall.cmd" echo echo.
>>"%TARGET%\uninstall.cmd" echo echo myclub-mcp is logged out and removed from Claude. You can now delete this folder:
>>"%TARGET%\uninstall.cmd" echo echo   %%~dp0
>>"%TARGET%\uninstall.cmd" echo pause

if "%MYCLUB_MCP_INSTALL_ONLY%"=="1" goto :done

echo.
echo Now your myClub login. Your password is typed here and stored only on this computer.
"%VENVPY%" -m myclub_mcp login
if errorlevel 1 goto :nologin

echo.
"%VENVPY%" -m myclub_mcp connect
if errorlevel 1 goto :noconnect

:done
echo.
echo Done. Quit Claude desktop fully and open it again, then ask it: What do I have in myClub next week?
echo To log in again, log out or remove the program later, double-click login.cmd, logout.cmd
echo or uninstall.cmd in this folder:
echo   %TARGET%
call :wait
exit /b 0

:nopython
echo Python 3.11 or newer is needed. Install it from https://www.python.org/downloads/
echo (tick "Add python.exe to PATH" in its installer), then run this again.
goto :stop

:storepython
echo The Python on this computer comes from the Microsoft Store, and that one does not work for this.
echo Install Python from https://www.python.org/downloads/ instead
echo (tick "Add python.exe to PATH" in its installer), then run this again.
goto :stop

:notunzipped
echo Could not find the program next to this installer.
echo Unzip the whole download first, then run install.cmd from the unzipped folder.
goto :stop

:nodownload
echo.
echo The parts this program needs could not be downloaded.
echo Check the internet connection and run install.cmd again.
goto :stop

:nologin
echo.
echo The program is installed, but the login did not finish, so it was not added to Claude.
echo Run install.cmd again to try once more.
goto :stop

:noconnect
echo.
echo The program is installed and you are logged in, but it could not be added to Claude desktop
echo automatically. The lines above say why and what to add by hand.
goto :stop

:failed
echo.
echo The installation did not finish. Nothing was added to Claude. Run install.cmd again to retry.

:stop
call :wait
exit /b 1

rem Keep a double-clicked window open until a key is pressed. Not when started from a
rem terminal by install.ps1, where the window stays open anyway.
:wait
if "%MYCLUB_MCP_INSTALL_ONLY%"=="1" exit /b 0
if "%MYCLUB_MCP_NO_PAUSE%"=="1" exit /b 0
pause
exit /b 0
