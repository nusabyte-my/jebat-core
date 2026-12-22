@echo off
REM === WA Baileys SSH Reverse Tunnel ===
REM Makes VPS:8085 forward to laptop:8085
REM Run this AFTER starting baileys-server.js

if "%VPS%"=="" (
  echo Set VPS to your server host, e.g.: set VPS=your-host
  exit /b 1
)

echo Starting SSH reverse tunnel...
echo VPS %VPS%:8085 -^> laptop:8085
echo.

:loop
ssh -R 8085:localhost:8085 -N -o "ServerAliveInterval=30" -o "ServerAliveCountMax=3" -o "ExitOnForwardFailure=yes" root@%VPS%
echo Tunnel dropped. Reconnecting in 5s...
timeout /t 5
goto loop
