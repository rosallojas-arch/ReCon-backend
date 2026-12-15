"""Send one manually verified RECon bench deposit through the laptop SSH tunnel."""

import argparse
from collections import deque
from decimal import Decimal, InvalidOperation
from getpass import getpass
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import re
import sys
import time
from uuid import uuid4

import serial


API_PORT = 18000
PENDING_FILE = Path("recon-bench-pending.json")
STABILITY_SAMPLES = 5
STABILITY_SPAN = Decimal("0.5")
EMPTY_TOLERANCE = Decimal("2.0")
DEPOSIT_MINIMUM = Decimal("3.0")


def read_weight(line):
    fields = line.decode("ascii", errors="replace").strip().split(",")
    if len(fields) != 5:
        return None
    try:
        weight = Decimal(fields[0])
    except InvalidOperation:
        return None
    return weight if weight.is_finite() else None


def wait_for_stable_weight(connection, accepts_weight):
    samples = deque(maxlen=STABILITY_SAMPLES)
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        line = connection.read_until(size=128)
        weight = read_weight(line) if line.endswith(b"\n") else None
        if weight is None or not accepts_weight(weight):
            samples.clear()
            continue
        samples.append(weight)
        if len(samples) == STABILITY_SAMPLES and max(samples) - min(samples) <= STABILITY_SPAN:
            return (sum(samples) / STABILITY_SAMPLES).quantize(Decimal("0.01"))
    raise RuntimeError("Timed out waiting for a stable reading. Check the tray and serial port.")


def capture_deposit(port, bin_id):
    input("Empty the tray and press Enter to open the serial port. ")
    with serial.Serial(port, 9600, timeout=1, exclusive=True) as connection:
        print("Waiting for an empty, tared tray...")
        empty_weight = wait_for_stable_weight(
            connection, lambda weight: abs(weight) <= EMPTY_TOLERANCE
        )
        input("Press Enter, then place one test item on the tray and let go. ")
        connection.reset_input_buffer()
        loaded_weight = wait_for_stable_weight(
            connection,
            lambda weight: weight - empty_weight >= DEPOSIT_MINIMUM,
        )

    deposit_weight = loaded_weight - empty_weight
    print(f"Measured deposit: {deposit_weight:.2f} g.")
    answer = input("Manually check the material. Type y (accepted), n (rejected), or Enter to cancel: ")
    answer = answer.strip().lower()
    if answer not in {"y", "n"}:
        return None
    return {
        "event_id": str(uuid4()),
        "bin": bin_id,
        "weight_grams": str(deposit_weight),
        "material_validated": answer == "y",
    }


def submit_deposit(payload, token):
    connection = HTTPConnection("127.0.0.1", API_PORT, timeout=10)
    try:
        connection.request(
            "POST",
            "/api/deposits/",
            body=json.dumps(payload),
            headers={"Authorization": f"Token {token}", "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        body = response.read()
        if response.status not in {200, 201}:
            detail = body.decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {response.status}: {detail}")
        result = json.loads(body)
        if result.get("event_id") != payload["event_id"]:
            raise RuntimeError("Unexpected response. The pending event ID was kept.")
        return response.status, result
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="/dev/ttyACM0", help="Arduino USB serial device")
    parser.add_argument("--bin", type=int, default=1, help="Django test bin ID")
    args = parser.parse_args()
    if args.bin < 1:
        parser.error("--bin must be a positive integer")

    try:
        if PENDING_FILE.exists():
            payload = json.loads(PENDING_FILE.read_text(encoding="utf-8"))
            print(f"Pending event {payload['event_id']} for bin {payload['bin']} ({payload['weight_grams']} g).")
            if input("Type y to retry this same event: ").strip().lower() != "y":
                return 0
        else:
            payload = capture_deposit(args.port, args.bin)
            if payload is None:
                print("Test canceled.")
                return 0
            with PENDING_FILE.open("x", encoding="utf-8") as pending:
                json.dump(payload, pending)

        token = getpass("Paste the recon-pi token: ").strip()
        if re.fullmatch(r"[0-9a-fA-F]{40}", token) is None:
            raise RuntimeError("Expected a 40-character token. Run again to retry the saved event.")

        http_status, result = submit_deposit(payload, token)
        deposit = result["deposit"]
        print(
            f"HTTP {http_status} | Deposit {deposit['id']} | "
            f"{deposit['weight_grams']} g | {deposit['status']} | "
            f"{deposit['minutes_earned']} minutes"
        )
        PENDING_FILE.unlink()
        return 0

    except (OSError, HTTPException, RuntimeError, ValueError, KeyError) as error:
        print(error, file=sys.stderr)
    except (KeyboardInterrupt, EOFError):
        print("\nTest stopped.", file=sys.stderr)

    if PENDING_FILE.exists():
        print("The event was saved. Rerun from this folder to retry the same event ID.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
