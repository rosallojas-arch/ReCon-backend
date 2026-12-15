"""Refresh expiring nftables guest leases from Django."""
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address, IPv4Network
import json
import os
import re
import subprocess
import time

NETWORK = IPv4Network("10.42.0.0/24")
NFT = "/usr/sbin/nft"
FLUSH = ["flush set inet recon_guest uplink", "flush set inet recon_guest downlink"]


def build_batch(leases):
    uplink, downlink = {}, {}
    for lease in leases:
        ip = IPv4Address(lease["ip"])
        mac, seconds = lease["mac"], lease["seconds"]
        if (ip not in NETWORK or ip in {NETWORK.network_address, NETWORK.broadcast_address, IPv4Address("10.42.0.1")}
                or not isinstance(mac, str) or not re.fullmatch(r"(?:[a-f0-9]{2}:){5}[a-f0-9]{2}", mac)
                or type(seconds) is not int or not 1 <= seconds <= 6):
            raise ValueError("Invalid gateway lease.")
        uplink[f"{ip} . {mac}"] = seconds
        downlink[str(ip)] = max(seconds, downlink.get(str(ip), 0))

    lines = FLUSH.copy()
    for name, elements in (("uplink", uplink), ("downlink", downlink)):
        if elements:
            values = ", ".join(f"{key} timeout {seconds}s" for key, seconds in elements.items())
            lines.append(f"add element inet recon_guest {name} {{ {values} }}")
    return "\n".join(lines) + "\n"


def fetch_leases(token):
    connection = HTTPConnection("127.0.0.1", 18000, timeout=2)
    try:
        connection.request("GET", "/api/gateway/leases/", headers={"Authorization": f"Token {token}"})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Django returned HTTP {response.status}.")
        data = json.loads(response.read(262144))
        return data["leases"]
    finally:
        connection.close()


def main():
    token = os.environ.get("RECON_DEVICE_TOKEN", "")
    if not re.fullmatch(r"[a-fA-F0-9]{40}", token):
        raise SystemExit("Configure RECON_DEVICE_TOKEN.")
    previous_error = None
    while True:
        try:
            leases = fetch_leases(token)
            subprocess.run([NFT, "-f", "-"], input=build_batch(leases), text=True, check=True, timeout=3)
            previous_error = None
        except (OSError, HTTPException, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            message = f"Lease update failed. Existing leases expire automatically. {error}"
            if message != previous_error:
                print(message, flush=True)
            previous_error = message
        time.sleep(2)


if __name__ == "__main__":
    main()
