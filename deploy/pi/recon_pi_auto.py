"""Forward confirmed RECon accepts and material rejections to the local Django bench server."""

import argparse
from collections import deque
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from getpass import getpass
from http.client import HTTPConnection, HTTPException
import json
import math
import os
from pathlib import Path
import re
import signal
import sqlite3
from statistics import median
import sys
from threading import Event, Thread
from uuid import uuid4

import serial

from recon_pi_bench import API_PORT, submit_deposit


DECISION = re.compile(
    r"# Decision: (ACCEPT CUP|ACCEPT PAPER|REJECT|TOO LIGHT) \| ([0-9]+\.[0-9]{2}) g \| IR/touch [01]/[01]"
)
MIN_ACCEPTED_GRAMS = Decimal("5.00")
TARE_READY = "# Tare complete. Ready for one item."
READY = "# Ready for next item."
CLEARED = "# Tray cleared after servo movement."
OUTBOX = Path.home() / ".recon-auto-outbox.sqlite3"
BIN_SENSOR_FIELDS = {"cup": 1, "paper": 2}
TELEMETRY_INTERVAL = 5


def bin_distance(line, sensor, empty_cm):
    fields = line.split(",")
    if len(fields) != 5 or any(value not in {"0", "1"} for value in fields[3:]):
        return None
    try:
        cm = float(fields[BIN_SENSOR_FIELDS[sensor]])
    except ValueError:
        return None
    return cm if 2 <= cm <= empty_cm + 3 else None


def send_bin_levels(samples, bin_id, token, stop):
    previous_error = None
    while not stop.wait(TELEMETRY_INTERVAL):
        try:
            fill_level = samples.popleft()
        except IndexError:
            continue
        try:
            with closing(HTTPConnection("127.0.0.1", API_PORT, timeout=3)) as http:
                http.request(
                    "POST", f"/api/bins/{bin_id}/telemetry/",
                    body=json.dumps({"fill_level": fill_level}),
                    headers={"Authorization": f"Token {token}", "Content-Type": "application/json"},
                )
                response = http.getresponse()
                response.read()
                if response.status != 204:
                    raise RuntimeError(f"HTTP {response.status} from bin telemetry endpoint")
            if previous_error is not None:
                print("Bin telemetry recovered.", flush=True)
            previous_error = None
        except (HTTPException, OSError, RuntimeError) as error:
            if str(error) != previous_error:
                print(f"Bin telemetry unavailable: {error}", file=sys.stderr, flush=True)
            previous_error = str(error)


class SortCycle:
    def __init__(self):
        self.ready = False
        self.pending = None
        self.cleared = False
        self.servo_disabled = False

    def read(self, line):
        if line.startswith("# Dry run."):
            self.servo_disabled = True
        elif line.startswith("# Start with an empty tray."):
            self.ready = False
            self.pending = None
            self.cleared = False
        elif line == TARE_READY:
            self.ready = True
        elif line.startswith("# Decision:"):
            decision = DECISION.fullmatch(line)
            can_record = self.ready and not self.servo_disabled
            self.pending = None
            self.ready = False
            self.cleared = False
            if can_record and decision:
                if decision[1] in {"REJECT", "TOO LIGHT"} or Decimal(decision[2]) >= MIN_ACCEPTED_GRAMS:
                    self.pending = (*decision.groups(), datetime.now(timezone.utc).isoformat())
        elif line == CLEARED:
            self.cleared = self.pending is not None
        elif line.startswith("# Tray did not clear"):
            if self.pending and self.pending[0].startswith("ACCEPT "):
                self.pending = None
            self.cleared = False
            self.ready = False
        elif line.startswith("# HX711 stopped responding"):
            self.pending = None
            self.cleared = False
            self.ready = False
        elif line == READY:
            result = self.pending
            if self.servo_disabled or (result and result[0].startswith("ACCEPT ") and not self.cleared):
                result = None
            self.pending = None
            self.cleared = False
            self.ready = True
            return result
        return None


def add_to_outbox(connection, payload):
    with connection:
        connection.execute("INSERT INTO outbox(payload) VALUES (?)", (json.dumps(payload),))


def send_outbox(path, token, stop):
    retry_delay = 1
    previous_error = None
    with closing(sqlite3.connect(path)) as connection:
        while not stop.is_set():
            row = connection.execute("SELECT id, payload FROM outbox ORDER BY id LIMIT 1").fetchone()
            if row is None:
                stop.wait(0.5)
                continue
            row_id, serialized = row
            payload = json.loads(serialized)
            try:
                status, result = submit_deposit(payload, token)
                deposit = result["deposit"]
            except (OSError, RuntimeError, HTTPException, ValueError, KeyError) as error:
                if str(error) != previous_error:
                    print(f"Django unavailable. Queued deposits will retry automatically: {error}",
                          file=sys.stderr, flush=True)
                previous_error = str(error)
                stop.wait(retry_delay)
                retry_delay = min(30, retry_delay * 2)
                continue

            with connection:
                connection.execute("DELETE FROM outbox WHERE id = ?", (row_id,))
            if previous_error is not None:
                print("Django connection recovered.", flush=True)
            previous_error = None
            retry_delay = 1
            print(
                f"HTTP {status} | Deposit {deposit['id']} | "
                f"{deposit['weight_grams']} g | {deposit['status']} | {deposit['minutes_earned']} minutes",
                flush=True,
            )


def monitor(port, bin_id, stop, connection=None, *, telemetry=None,
            bin_sensor="paper", empty_cm=42.0, full_cm=5.0):
    reader = SortCycle()
    distance_samples = deque(maxlen=5)
    with serial.Serial(port, 9600, timeout=0.5, exclusive=True) as arduino:
        print("Waiting for the Arduino to report that the tray is ready.", flush=True)
        while not stop.is_set():
            raw = arduino.read_until(size=160)
            if not raw.endswith(b"\n"):
                continue
            line = raw.decode("ascii", errors="replace").strip()
            if not line.startswith("#"):
                if telemetry is not None and line.count(",") == 4:
                    cm = bin_distance(line, bin_sensor, empty_cm)
                    if cm is None:
                        distance_samples.clear()
                        telemetry.clear()
                    else:
                        distance_samples.append(cm)
                        if len(distance_samples) == distance_samples.maxlen:
                            fill = (empty_cm - median(distance_samples)) / (empty_cm - full_cm) * 100
                            telemetry.append(round(max(0, min(100, fill)), 2))
                continue
            print(line, flush=True)

            result = reader.read(line)
            if result is None:
                continue
            decision, weight, captured_at = result
            if decision in {"REJECT", "TOO LIGHT"}:
                print(f"{decision} item | {weight} g", flush=True)
            else:
                route = decision.removeprefix("ACCEPT ")
                print(f"Completed {route} cycle | {weight} g", flush=True)
            if connection is not None:
                payload = {
                    "event_id": str(uuid4()),
                    "bin": bin_id,
                    "weight_grams": weight,
                    "material_validated": decision != "REJECT",
                    "captured_at": captured_at,
                }
                add_to_outbox(connection, payload)
                print(f"Queued event {payload['event_id']}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="/dev/ttyACM0")
    parser.add_argument("--bin", type=int, default=1)
    parser.add_argument("--submit", action="store_true", help="Record completed cycles in Django")
    parser.add_argument("--unattended", action="store_true", help="Read the token from the service environment")
    parser.add_argument("--bin-sensor", choices=BIN_SENSOR_FIELDS, default=os.environ.get("RECON_BIN_SENSOR", "paper"))
    parser.add_argument("--empty-cm", type=float, default=os.environ.get("RECON_BIN_EMPTY_CM", "42"))
    parser.add_argument("--full-cm", type=float, default=os.environ.get("RECON_BIN_FULL_CM", "5"))
    args = parser.parse_args()
    if args.bin < 1:
        parser.error("--bin must be a positive integer")
    if args.unattended and not args.submit:
        parser.error("--unattended requires --submit")
    if args.bin_sensor not in BIN_SENSOR_FIELDS:
        parser.error("The bin sensor must be paper or cup")
    if not math.isfinite(args.empty_cm) or not 2 <= args.full_cm < args.empty_cm:
        parser.error("Bin calibration must satisfy 2 <= full distance < empty distance")

    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_args: stop.set())
    sender = None
    level_sender = None
    try:
        if args.unattended:
            print("Starting serial monitoring. The tray must be empty for startup tare.", flush=True)
            if not Path(args.port).exists():
                print(f"Waiting for Arduino serial device {args.port}.", flush=True)
                while not Path(args.port).exists():
                    if stop.wait(1):
                        return 0
        else:
            input("Empty the tray and press Enter. Do this before each serial restart. ")
        if not args.submit:
            print("Monitor mode. Django submissions are off.")
            monitor(args.port, args.bin, stop)
            return 0

        token = (os.environ.get("RECON_DEVICE_TOKEN", "") if args.unattended else
                 getpass("Paste the recon-pi token: ")).strip()
        if re.fullmatch(r"[0-9a-fA-F]{40}", token) is None:
            raise RuntimeError("Expected a 40-character recon-pi token.")

        with closing(sqlite3.connect(OUTBOX)) as connection:
            with connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
                )
            sender = Thread(target=send_outbox, args=(OUTBOX, token, stop), daemon=True)
            sender.start()
            levels = deque(maxlen=1)
            level_sender = Thread(target=send_bin_levels, args=(levels, args.bin, token, stop), daemon=True)
            level_sender.start()
            monitor(args.port, args.bin, stop, connection, telemetry=levels,
                    bin_sensor=args.bin_sensor, empty_cm=args.empty_cm, full_cm=args.full_cm)
            return 0 if stop.is_set() else 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
        return 0
    except (OSError, RuntimeError, sqlite3.Error) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        stop.set()
        if sender:
            sender.join(timeout=11)
        if level_sender:
            level_sender.join(timeout=4)


if __name__ == "__main__":
    sys.exit(main())
