@echo off
setlocal
cd /d "%~dp0"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0setup-cis.ps1" %1
set "rc=%errorlevel%"
if /i not "%~1"=="-CheckOnly" pause
exit /b %rc%
