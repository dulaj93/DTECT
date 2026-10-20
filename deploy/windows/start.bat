@echo off
rem ATB v5 — double-click to start (add "simulate" to run without hardware: start.bat simulate)
if /I "%1"=="simulate" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -Simulate
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
)
pause
