@echo off
setlocal
set "recon_host=recon@192.168.8.104"
set "staff_root=http://127.0.0.1:8000/RECon/"
curl.exe -fs -o NUL --max-time 2 "%staff_root%"
if not errorlevel 1 (
    start "" "%staff_root%#/dashboard"
    exit /b 0
)
powershell.exe -NoProfile -Command "if (Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue) { exit 1 }"
if errorlevel 1 (
    echo Windows port 8000 is already in use. Close the previous development server or stale SSH tunnel.
    pause
    exit /b 1
)
start "RECon staff SSH tunnel" ssh.exe -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -L 127.0.0.1:8000:127.0.0.1:18000 %recon_host%
echo Enter the Pi password in the SSH window if prompted. Keep that window open.
for /L %%i in (1,1,30) do (
    curl.exe -fs -o NUL --max-time 2 "%staff_root%"
    if not errorlevel 1 (
        start "" "%staff_root%#/dashboard"
        exit /b 0
    )
    timeout /t 2 /nobreak > NUL
)
echo Could not reach the Pi staff dashboard. Check the SSH window and recon-django on the Pi.
pause
exit /b 1
