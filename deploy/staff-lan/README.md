# RECon staff dashboard without the SSH shortcut

This adds a browser-only staff address on the DITO network. It uses the
existing Raspberry Pi dashboard, Django database, and staff accounts. It does
not replace the guest portal or change Wi-Fi rewards. The SSH shortcut stays
available for recovery.

- Staff bookmark: https://192.168.8.104:8443/RECon/#/dashboard
- Django admin: https://192.168.8.104:8443/admin/
- Guest portal QR: http://10.42.0.1:8081/

Reserve the Pi's Ethernet address in the DITO router if it supports DHCP
reservations. Use the Pi's Ethernet MAC from 'ip link show eth0'. The browser
address and TLS certificate use the Ethernet IP. If it changes, rerun the
installer for the new IP; the Pi retains its local certificate authority.

## 1. One-time setup on the Pi

Keep your laptop on DITO Wi-Fi. Extract this ZIP, then open Windows PowerShell.
When prompted, paste the extracted folder path containing Pi and README.md:

    $bundle = (Read-Host 'Extracted RECon-Staff-LAN folder').Trim('"')
    Get-ChildItem -LiteralPath $bundle
    ssh recon@192.168.8.104 "mkdir -p ~/recon-staff-lan"
    scp -r "$bundle\Pi" recon@192.168.8.104:recon-staff-lan/
    ssh recon@192.168.8.104

At the Pi prompt, during a quiet period with no active guest sessions:

    cd ~/recon-staff-lan/Pi
    sudo bash install-staff-lan.sh

The installer checks that Django already serves the built staff site locally.
It installs Caddy if needed, creates a dedicated HTTPS service, adds the staff
LAN IP to Django's kiosk settings, and verifies the dashboard and session API
over HTTPS. It binds the public-facing listener to the Pi's Ethernet IP and
restricts access to the DITO subnet. It never binds Gunicorn to the LAN.
Do not add a router port forward.

The installer prints the SHA-256 hash of the public certificate and the
bookmark URL. If the Pi no longer has 192.168.8.104, substitute its actual
Ethernet IPv4 address in the Windows commands and run the installer with
that address as an argument.

## 2. One-time setup per authorized Windows account

From a Windows PowerShell prompt, download the certificate from your Pi over
SSH. Compare the Windows hash to the SHA-256 reported by the Pi installer
before trusting it:

    $cert = Join-Path $env:USERPROFILE 'Downloads\RECon-Staff-CA.cer'
    scp recon@192.168.8.104:RECon-Staff-CA.cer "$cert"
    Get-FileHash -Algorithm SHA256 "$cert"

When the hashes match, install it into the current Windows user's trusted
root store:

    certutil.exe -user -addstore Root "$cert"

Accept the Windows trust prompt for this verified certificate. Share/import
only the public .cer file, never the CA private keys. If school policy limits
certificate installation, ask campus IT to install the verified certificate
or continue using the existing SSH shortcut.

On that laptop, connect to DITO Wi-Fi and bookmark:

    https://192.168.8.104:8443/RECon/#/dashboard

Use your normal RECon staff login. The browser reaches the Pi directly on the
LAN, so PowerShell, Vite, and the SSH window can all be closed. For another
laptop or Windows account, repeat the certificate step once.

## 3. Verify and roll back

On the Pi:

    sudo systemctl status recon-staff-lan recon-django --no-pager
    sudo journalctl -u recon-staff-lan -u recon-django -n 40 --no-pager

Test the browser bookmark with the SSH window closed and verify the usual
admin login, Wi-Fi sessions, and live bin reading. On a phone connected to
RECon_Wi-Fi with mobile data off, verify that the guest portal still opens
and the staff LAN bookmark does not open. If the certificate fails, check
the IP, the imported certificate, and the hash. Do not bypass the warning.

If needed, restore the original SSH-only behavior from the Pi:

    sudo systemctl disable --now recon-staff-lan
    sudo rm -f /etc/systemd/system/recon-django.service.d/staff-lan.conf
    sudo systemctl daemon-reload
    sudo systemctl restart recon-django

The removal above targets only the drop-in added by this installer. The SQLite
database, guest portal, SSH shortcut, and Arduino services are preserved.
