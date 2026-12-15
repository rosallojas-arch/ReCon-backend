# RECon kiosk finalization

Apply this to the working Pi deployment after the timed Wi-Fi, onboarding,
live bin, and admin refinement updates. This package adds automatic retry
for queued deposits and serves the staff dashboard from the Pi. The guest
portal still uses Flask at http://10.42.0.1:8081/. Django still listens on
the Pi's loopback port 18000 and staff access it through SSH.

The install script changes existing source and boot settings. Schedule it
when nobody is depositing. Empty the tray before running it since restarting
the bridge can reset the Mega and run its startup tare.

## 1. Windows PowerShell — build and upload

Extract to Downloads\RECon-Kiosk-Finalization. From PowerShell on the DITO
network, run this using the final frontend source you want deployed:

    $bundle = Join-Path $env:USERPROFILE 'Downloads\RECon-Kiosk-Finalization'
    cd "C:\Users\Gypsy Dane\Projects\RECon-original-update\RECon"
    npm.cmd run build
    scp -r .\dist recon@192.168.8.104:recon-portal/
    ssh recon@192.168.8.104 "mkdir -p ~/recon-kiosk-finalization"
    scp -r "$bundle\Django" "$bundle\Pi" "$bundle\install-on-pi.sh" recon@192.168.8.104:recon-kiosk-finalization/
    ssh recon@192.168.8.104

Use the existing VITE_RECON_BIN_CODE when you build if your deployed bin uses
a code other than RECON-TEST-01. If the Pi's Ethernet address changes, use
its current address in these commands. The guest QR still uses the Pi's
hotspot address.

## 2. Pi SSH prompt — install the finalization

With the tray empty and no guest using the kiosk:

    cd ~/recon-kiosk-finalization
    bash install-on-pi.sh

The installer checks for the existing Pi services, firewall table, hotspot,
and WhiteNoise package. It backs up replaced source files, copies the same
guest build into Django's staff asset folder, verifies the Django settings,
prioritizes the existing RECon-Test hotspot at boot, and enables the six
services. It restarts Django and checks the staff page and API before it
restarts the bridge. It keeps the existing database and environment files.
There is no new database migration. If a preflight check fails, fix the
existing Pi component before proceeding. Keep the backup path printed by the
installer.

Verify on the Pi:

    systemctl is-enabled recon-django recon-portal recon-gate recon-gateway recon-captive recon-bridge
    systemctl is-active recon-django recon-portal recon-gate recon-gateway recon-captive recon-bridge
    curl -fsS -o /dev/null -w 'Staff dashboard HTTP %{http_code}\n' http://127.0.0.1:18000/RECon/
    curl -fsS http://10.42.0.1:8081/healthz

Expected: all six services enabled and active; staff HTTP 200; guest health
JSON. The gate is a oneshot service, so “active (exited)” for recon-gate is
normal. The serial bridge waits for the configured USB device during startup.
Django outages do not reset or reopen the serial device.

## 3. Windows staff access

Double-click Windows\Open-RECon-Staff.cmd to open the built dashboard.
Use the existing Pi credentials for SSH if prompted, then the Django staff
account at the login page. Leave the SSH tunnel open while using the dashboard.
The same tunnel still gives access to http://127.0.0.1:8000/admin/.

Close a stale tunnel or Windows dev server if it is occupying port 8000.
Vite and Windows Django are unnecessary for this deployment. The laptop
may be turned off while guests use the kiosk.

## 4. Keep the release in GitHub

The supplied screenshots showed backend main at 08df70f and frontend
frontend/tab-branding at 62c3907. Those are the confirmed push points before
this finalization. Update your Windows backend source with the two runtime
files under Django\recon_backend and the accompanying test. Merge the new
ignore patterns from Django\.gitignore into your own .gitignore. Check the
staged diff for any local database backups or environment files before pushing.

DeploymentReference\Pi contains the complete Pi service and application
sources for storing under deploy\pi in the backend repo. This installer
does not overwrite those active services or the live firewall. Keep the
Windows launcher in your deployment source if useful. Do not commit
/etc/recon-device.env, /etc/recon-django.env, any SQLite database or backup,
staff_static, or the frontend dist folder. Push the backend and frontend
branches, review the GitHub commits, and record the exact hashes used for
the kiosk.

## 5. Acceptance checks

1. With the tray empty, reboot the Pi. Disconnect or shut down the laptop.
   On a phone with mobile data off, join the hotspot via the Wi-Fi QR and
   use the portal QR if the automatic prompt is skipped. Verify that an
   accepted deposit earns the correct minutes and Start Session gives the
   phone internet. Pause or expire it while another phone stays online.
2. From the laptop, open the new staff shortcut. Check the new deposit,
   Wi-Fi session, and live bin readings. Move a flat card below the paper-bin
   sensor and confirm the timestamp and fill level update.
3. During a controlled bench test with no paid users, reserve the tray first.
   On the Pi stop Django, insert an accepted item, then start Django again:

       sudo systemctl stop recon-django
       # Insert one accepted item now, within the original reservation window.
       sudo systemctl start recon-django
       sudo journalctl -u recon-bridge -n 35 --no-pager

   Check for a retry and eventual submission, exactly one deposit record,
   and no serial restart. The same event ID and observation time are retained.
   Correct configuration or hardware faults still need operator attention.
4. Confirm USB, power, and sensors are secured after mounting. Empty the
   weighing tray before any power cycle or deliberate serial restart.
