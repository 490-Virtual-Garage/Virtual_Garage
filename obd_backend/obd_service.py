import os
import threading
import obd


# Adapter configuration
PORT = os.getenv("OBD_PORT", "COM3")
BAUDRATE = 115200
TIMEOUT = 10

# Only one scan can own the serial port at a time
_scan_lock = threading.Lock()


def connect_obd():
    conn = obd.OBD(
        portstr=PORT,
        baudrate=BAUDRATE,
        fast=False,
        timeout=TIMEOUT
    )

    if not conn.is_connected():
        status = conn.status()
        conn.close()
        raise RuntimeError(f"Could not connect to vehicle: {status}")

    return conn


def get_value(response):
    if response.is_null():
        return None

    raw = response.value
    value = getattr(raw, "magnitude", raw)

    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode(errors="ignore").replace("\x00", "").strip()

    if isinstance(value, (int, float, str, bool)) or value is None:
        return value

    return str(value)


def get_unit(response):
    if response.is_null():
        return None

    units = getattr(response.value, "units", None)
    return str(units) if units is not None else None


def get_dtcs(response):
    if response.is_null():
        return None  # read failed, not "no codes"

    return [
        {"code": code, "description": description}
        for code, description in (response.value or [])
    ]


def _scan_vehicle():
    conn = connect_obd()

    try:
        # Retrieve vehicle information
        vin_response = conn.query(obd.commands.VIN)
        vin = get_value(vin_response)

        if isinstance(vin, str):
            vin = vin.strip() or None

        protocol = conn.protocol_name()

        # Retrieve RPM and speed
        rpm_response = conn.query(obd.commands.RPM)
        speed_response = conn.query(obd.commands.SPEED)

        readings = {
            "rpm": {
                "value": get_value(rpm_response),
                "unit": get_unit(rpm_response)
            },
            "speed": {
                "value": get_value(speed_response),
                "unit": get_unit(speed_response)
            }
        }

        # Retrieve stored and pending DTCs
        stored_response = conn.query(obd.commands.GET_DTC)
        pending_response = conn.query(obd.commands.GET_CURRENT_DTC)

        dtcs = {
            "stored": get_dtcs(stored_response),               # None = couldn't read
            "pending": get_dtcs(pending_response) or [],       # clean cars often answer NO DATA on mode 07
        }

        return {
            "vehicle": {
                "vin": vin,
                "protocol": protocol
            },
            "readings": readings,
            "dtcs": dtcs
        }

    finally:
        conn.close()


def scan_vehicle():
    if not _scan_lock.acquire(blocking=False):
        raise RuntimeError("A scan is already in progress")
    try:
        return _scan_vehicle()
    finally:
        _scan_lock.release()