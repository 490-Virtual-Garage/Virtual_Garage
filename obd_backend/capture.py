import json, os, time, uuid
from datetime import datetime
import obd
import urllib.request
import urllib.error


PORT = "COM3"
API_URL = "http://127.0.0.1:8001/captures"
DURATION_S = 60
VEHICLE = "2025 Hyundai Elantra"
MAX_DEAD_PASSES = 3  # consecutive all-null passes before we assume the car stopped answering

WANTED = [obd.commands.RPM, obd.commands.SPEED, obd.commands.ENGINE_LOAD,
          obd.commands.THROTTLE_POS, obd.commands.INTAKE_TEMP, obd.commands.MAF,
          obd.commands.SHORT_FUEL_TRIM_1, obd.commands.LONG_FUEL_TRIM_1, obd.commands.O2_B1S1,
          obd.commands.EVAPORATIVE_PURGE, obd.commands.EVAP_VAPOR_PRESSURE, obd.commands.COOLANT_TEMP]



def now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def to_row(cmd, response):
    value, unit = None, None
    if not response.is_null():
        raw = response.value
        # Most PIDs are Pint quantities, but some return strings/status objects
        value = getattr(raw, "magnitude", raw)
        units = getattr(raw, "units", None)
        unit = str(units) if units is not None else None
    return {"t": now(), "pid": cmd.name, "value": value, "unit": unit}


def dtc_list(response):
    # None = couldn't read; [] = car answered with no codes.
    # python-obd gives DTCs as (code, description) tuples; JSON wants dicts
    if response.is_null():
        return None
    return [{"code": code, "description": desc} for code, desc in (response.value or [])]


def post_capture(capture):
    data = json.dumps(capture, default=str).encode("utf-8")
    request = urllib.request.Request(
        API_URL, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            print("Uploaded:", response.status, json.loads(response.read()))
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        print("Upload failed (capture is still saved locally):", e)


def main():
    conn = obd.OBD(portstr=PORT, baudrate=115200, fast=False, timeout=10)
    status = conn.status()
    if status != obd.OBDStatus.CAR_CONNECTED:
        # ELM_CONNECTED = adapter is fine, car isn't answering (usually ignition off)
        hint = " Turn the ignition on and retry." if status == obd.OBDStatus.ELM_CONNECTED else ""
        print(f"Could not reach the car ({status}).{hint}")
        conn.close()
        return

    try:
        # Session info
        vin = conn.query(obd.commands.VIN)
        vin = None if vin.is_null() else vin.value
        if isinstance(vin, (bytes, bytearray)):
            vin = bytes(vin).decode(errors="ignore")
        if isinstance(vin, str):
            vin = vin.replace("\x00", "").strip() or None

        session = {
            "session_id": str(uuid.uuid4()),
            "vehicle": VEHICLE,
            "vin": vin,
            "protocol": conn.protocol_name(),
            "started_at": now(),
            "ended_at": None,
        }
        print("Session:", session)

        # Only poll the PIDs this car actually supports
        pids = [cmd for cmd in WANTED if conn.supports(cmd)]
        print("Polling:", [cmd.name for cmd in pids])
        if not pids:
            print("None of the wanted PIDs are supported.")
            return

        # Stored and pending DTCs
        dtcs = {
            "stored": dtc_list(conn.query(obd.commands.GET_DTC)),
            "pending": dtc_list(conn.query(obd.commands.GET_CURRENT_DTC)),
        }
        print("DTCs:", dtcs)

        # Polling loop
        readings = []
        dead_passes = 0
        start = time.monotonic()
        print(f"Capturing for {DURATION_S}s (Ctrl+C to stop early)...")
        try:
            while time.monotonic() - start < DURATION_S:
                rows = [to_row(cmd, conn.query(cmd)) for cmd in pids]
                readings.extend(rows)
                dead_passes = dead_passes + 1 if all(r["value"] is None for r in rows) else 0
                if dead_passes >= MAX_DEAD_PASSES:
                    print("Car stopped answering, saving what was captured.")
                    break
        except KeyboardInterrupt:
            print("Stopped early, saving what was captured.")
    finally:
        conn.close()

    # Save to captures/<timestamp>.json
    session["ended_at"] = now()
    capture = {
        "session": session,
        "supported_pids": [cmd.name for cmd in pids],
        "dtcs": dtcs,
        "readings": readings,
    }
    os.makedirs("captures", exist_ok=True)
    filename = datetime.now().strftime("captures/%Y-%m-%d_%H-%M-%S.json")
    with open(filename, "w") as f:
        json.dump(capture, f, indent=2, default=str)
    print(f"Saved {len(readings)} readings to {filename}")

    post_capture(capture)


if __name__ == "__main__":
    main()