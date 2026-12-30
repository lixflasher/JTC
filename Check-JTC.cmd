@echo off
setlocal
if not exist "%~dp0check-jtc.ps1" (
  echo [MISSING] check-jtc.ps1 - Extract the complete JTC ZIP to a new folder.
  if /i not "%~1"=="-CheckOnly" pause
  exit /b 1
)
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "%~dp0check-jtc.ps1"
set "rc=%errorlevel%"
if /i not "%~1"=="-CheckOnly" pause
exit /b %rc%
