"""
FILE OVERVIEW
OBD-II hex decoder.

Takes the raw hex replies the browser read from the car (modes 03, 07 and 0A)
and decodes them into DTC codes like P0441, tagged stored, pending or
permanent. Handles CAN multi-frame replies and validates input before
decoding. Used by POST /scans via decode_scan().
"""

import re

# Response header byte per request mode: 03 -> 43, 07 -> 47, 0A -> 4A
HEADERS = {"stored": 0x43, "pending": 0x47, "permanent": 0x4A}
CAN_PROTOCOLS = set("6789")  # ATDPN 6-9 = ISO 15765 CAN; 1-5 are J1850/ISO 9141/KWP

MAX_LEN = 4096
_ALLOWED = re.compile(r"^[0-9A-Fa-f\s:]*$")
_PROTOCOL = re.compile(r"^A?[0-9A]$")  # ATDPN prefixes "A" when auto-detected (e.g. "A6")
_LENGTH_LINE = re.compile(r"^[0-9A-F]{3}$")  # CAN multi-frame byte-count line, e.g. "00E"
_FRAME_LINE = re.compile(r"^(\d+):\s*(.*)$")  # "0: 43 04 ..." / "1: 02 34 ..."


class InvalidScan(ValueError):
    pass


def validate(protocol: str, results: dict) -> str:
    protocol = protocol.strip().upper()
    if not _PROTOCOL.match(protocol):
        raise InvalidScan(f"Unknown protocol {protocol!r}")
    for kind, text in results.items():
        if kind not in HEADERS:
            raise InvalidScan(f"Unknown scan kind {kind!r}")
        if len(text) > MAX_LEN or not _ALLOWED.match(text):
            raise InvalidScan(f"Bad reply for {kind}")
    return protocol


def _messages(text: str) -> list[list[int]]:
    """Split a raw reply into one byte list per ECU message, joining CAN multi-frame lines."""
    messages: list[str] = []
    for line in text.replace("\r", "\n").split("\n"):
        line = line.strip().upper()
        if not line or _LENGTH_LINE.match(line):
            continue
        frame = _FRAME_LINE.match(line)
        if frame and int(frame.group(1)) > 0 and messages:
            messages[-1] += frame.group(2)  # continuation frame
        else:
            messages.append(frame.group(2) if frame else line)

    out = []
    for m in messages:
        hexstr = re.sub(r"\s+", "", m)
        if len(hexstr) % 2:
            hexstr = hexstr[:-1]
        out.append(list(bytes.fromhex(hexstr)))
    return out


def _code(b0: int, b1: int) -> str:
    return "PCBU"[b0 >> 6] + str((b0 >> 4) & 0x3) + f"{b0 & 0xF:X}{b1:02X}"


def decode_scan(payload: dict, descriptions: dict | None = None) -> list[dict]:
    """payload = {"protocol", "scannedAt", "results": {kind: raw_text}} -> [{code, status, description}]"""
    results = payload.get("results", {})
    protocol = validate(payload.get("protocol", ""), results)
    is_can = protocol[-1] in CAN_PROTOCOLS  # "A6" and "6" both end in the protocol number
    descriptions = descriptions or {}

    found: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for kind, text in results.items():
        for msg in _messages(text):
            if not msg or msg[0] != HEADERS[kind]:
                continue
            body = msg[2:] if is_can else msg[1:]  # CAN adds a DTC-count byte after the header
            for i in range(0, len(body) - 1, 2):
                b0, b1 = body[i], body[i + 1]
                if b0 == 0 and b1 == 0:
                    continue  # padding
                code = _code(b0, b1)
                if (kind, code) not in seen:  # several ECUs can report the same code
                    seen.add((kind, code))
                    found.append({"code": code, "status": kind, "description": descriptions.get(code)})
    return found