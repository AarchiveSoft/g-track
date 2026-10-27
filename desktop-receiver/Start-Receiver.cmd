@echo off
rem Double-click to start the receiver. Keep the window open while scanning.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ReceiveTrackingNumbers.ps1" %*
pause
