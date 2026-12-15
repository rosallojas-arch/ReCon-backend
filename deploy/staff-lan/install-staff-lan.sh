#!/bin/bash
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    echo 'Run this script on the Pi with sudo.' >&2
    exit 1
fi

package_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
backend_dir=/home/recon/recon-backend
requested_ip=${1:-192.168.8.104}
read -r lan_ip lan_subnet < <(ip -j -4 addr show dev eth0 | python3 -c '
import ipaddress
import json
import sys
wanted = ipaddress.IPv4Address(sys.argv[1])
for link in json.load(sys.stdin):
    for addr in link["addr_info"]:
        if addr["local"] == str(wanted):
            prefix = addr["prefixlen"]
            network = ipaddress.IPv4Interface(f"{wanted}/{prefix}").network
            print(wanted, network)
            sys.exit()
sys.exit("The requested staff IP is not assigned to the Pi Ethernet interface.")
' "$requested_ip")

curl -fsS --max-time 3 -o /dev/null http://127.0.0.1:18000/RECon/
sudo -u recon "$backend_dir/.venv/bin/python" -c 'import whitenoise'

if ! command -v caddy >/dev/null; then
    apt-get update
    apt-get install -y caddy
    # The Debian package's default service is unused by this installation.
    systemctl disable --now caddy.service
fi

install -d -m 755 /etc/recon-staff-lan /etc/systemd/system/recon-django.service.d
sed -e "s|RECON_LAN_IP|$lan_ip|g" -e "s|RECON_LAN_SUBNET|$lan_subnet|g"     "$package_dir/Caddyfile.template" > /etc/recon-staff-lan/Caddyfile
install -m 644 "$package_dir/recon-staff-lan.service" /etc/systemd/system/
install -m 644 "$package_dir/staff_lan_settings.py" "$package_dir/staff_lan_cookies.py" "$backend_dir/recon_backend/"
chown recon:recon "$backend_dir/recon_backend/"staff_lan_{settings,cookies}.py

/usr/bin/caddy adapt --adapter caddyfile --config /etc/recon-staff-lan/Caddyfile >/dev/null
(
    cd "$backend_dir"
    sudo -u recon env DJANGO_SETTINGS_MODULE=recon_backend.staff_lan_settings         RECON_STAFF_LAN_HOST="$lan_ip" .venv/bin/python manage.py check
)
printf '[Service]\nEnvironment=DJANGO_SETTINGS_MODULE=recon_backend.staff_lan_settings\nEnvironment=RECON_STAFF_LAN_HOST=%s\n' "$lan_ip"     > /etc/systemd/system/recon-django.service.d/staff-lan.conf

systemctl daemon-reload
systemctl restart recon-django
systemctl enable recon-staff-lan
systemctl restart recon-staff-lan

ca=/var/lib/recon-staff-lan/caddy/pki/authorities/local/root.crt
for attempt in {1..15}; do
    if [[ -f "$ca" ]] &&
       curl -fs --max-time 2 --cacert "$ca" -o /dev/null "https://$lan_ip:8443/RECon/" &&
       curl -fs --max-time 2 --cacert "$ca" -o /dev/null "https://$lan_ip:8443/RECon/api/staff-session/"; then
        der=$(mktemp)
        openssl x509 -in "$ca" -outform DER -out "$der"
        install -m 644 -o recon -g recon "$der" /home/recon/RECon-Staff-CA.cer
        rm -f "$der"
        echo "Staff dashboard: https://$lan_ip:8443/RECon/#/dashboard"
        echo 'Public trust certificate: /home/recon/RECon-Staff-CA.cer'
        sha256sum /home/recon/RECon-Staff-CA.cer
        exit 0
    fi
    sleep 1
done
echo 'Staff HTTPS did not pass the local health check. Use the README troubleshooting or rollback steps.' >&2
exit 1
