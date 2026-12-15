import json
import os
import re
import subprocess
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

from flask import Flask, Response, redirect, request

app = Flask(__name__, static_folder=str(Path(__file__).parent / "dist"), static_url_path="/RECon")
app.config["MAX_CONTENT_LENGTH"] = 4096
HOTSPOT = IPv4Network("10.42.0.0/24")


@app.get("/")
def home():
    return redirect("/RECon/#/m/")


@app.get("/RECon/")
def portal():
    return app.send_static_file("index.html")


@app.get("/healthz")
def health():
    return {"status": "ok", "service": "recon-portal"}


def phone_address():
    try:
        ip = IPv4Address(request.remote_addr)
        if ip not in HOTSPOT or ip in {HOTSPOT.network_address, HOTSPOT.broadcast_address, IPv4Address("10.42.0.1")}:
            return None
        output = subprocess.check_output(
            ["ip", "-j", "-4", "neigh", "show", "to", str(ip), "dev", "wlan0"],
            timeout=2,
        )
        for neighbor in json.loads(output):
            mac = neighbor.get("lladdr", "").lower()
            if re.fullmatch(r"(?:[a-f0-9]{2}:){5}[a-f0-9]{2}", mac):
                return str(ip), mac
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return None


def proxy(path, payload=None, device_auth=False):
    guest = request.headers.get("X-RECon-Guest", "")
    if not re.fullmatch(r"[a-f0-9]{32}", guest):
        return {"error": "Missing or invalid guest session."}, 400
    headers = {"Accept": "application/json", "X-RECon-Guest": guest}
    if device_auth:
        token = os.environ.get("RECON_DEVICE_TOKEN", "")
        if not re.fullmatch(r"[a-fA-F0-9]{40}", token):
            return {"error": "The Pi gateway token is not configured."}, 503
        headers["Authorization"] = f"Token {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"

    upstream = HTTPConnection("127.0.0.1", 18000, timeout=5)
    try:
        upstream.request(request.method, path, None if payload is None else json.dumps(payload), headers)
        result = upstream.getresponse()
        if not result.getheader("Content-Type", "").startswith("application/json"):
            return {"error": "The Django portal API is unavailable. Check the backend update."}, 502
        return Response(result.read(), status=result.status, mimetype="application/json",
                        headers={"Cache-Control": "no-store"})
    except (OSError, HTTPException):
        return {"error": "Flask cannot reach Django."}, 502
    finally:
        upstream.close()


@app.route("/RECon/api/portal/reservation/", methods=["GET", "POST"])
def reservation():
    payload = None
    if request.method == "POST":
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return {"error": "A bin code is required."}, 400
        payload = {"bin_code": body.get("bin_code")}
    return proxy("/api/portal/reservation/", payload)


@app.route("/RECon/api/portal/sessions/", methods=["GET", "POST"])
def sessions():
    payload = None
    if request.method == "POST":
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return {"error": "A session action is required."}, 400
        address = phone_address()
        if address is None:
            return {"error": "Open the portal on your phone while connected to RECon Wi-Fi."}, 400
        ip, mac = address
        payload = {"session_id": body.get("session_id"), "action": body.get("action"), "ip": ip, "mac": mac}
    return proxy("/api/portal/sessions/", payload, device_auth=True)
