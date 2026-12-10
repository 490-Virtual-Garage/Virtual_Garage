/**
 * FILE OVERVIEW
 * Browser-side live sensor (PID) readings over Web Serial.
 *
 * Asks the car which mode 01 PIDs it supports, then reads one snapshot of each
 * supported PID in the PIDS table and decodes the raw hex into values with
 * units. PID names match python-OBD's, so the readings can be bundled into a
 * capture for POST /captures.
 */

import type { Send } from "../hooks/useSerialAdapter";

export interface PidReading {
    pid: string; // python-OBD style name, so captures match what the diagnosis engine expects
    value: number | null; // null = car didn't answer this PID
    unit: string;
}

interface PidDef {
    code: string; // mode 01 PID, hex
    name: string;
    unit: string;
    bytes: number;
    decode: (b: number[]) => number;
}

// Standard SAE J1979 mode 01 formulas. A = first data byte, B = second.
export const PIDS: PidDef[] = [
    { code: "0C", name: "RPM", unit: "rpm", bytes: 2, decode: ([a, b]) => (a * 256 + b) / 4 },
    { code: "0D", name: "SPEED", unit: "km/h", bytes: 1, decode: ([a]) => a },
    { code: "04", name: "ENGINE_LOAD", unit: "%", bytes: 1, decode: ([a]) => (a * 100) / 255 },
    { code: "05", name: "COOLANT_TEMP", unit: "°C", bytes: 1, decode: ([a]) => a - 40 },
    { code: "11", name: "THROTTLE_POS", unit: "%", bytes: 1, decode: ([a]) => (a * 100) / 255 },
    { code: "0F", name: "INTAKE_TEMP", unit: "°C", bytes: 1, decode: ([a]) => a - 40 },
    { code: "10", name: "MAF", unit: "g/s", bytes: 2, decode: ([a, b]) => (a * 256 + b) / 100 },
    { code: "0B", name: "INTAKE_PRESSURE", unit: "kPa", bytes: 1, decode: ([a]) => a },
    { code: "06", name: "SHORT_FUEL_TRIM_1", unit: "%", bytes: 1, decode: ([a]) => ((a - 128) * 100) / 128 },
    { code: "07", name: "LONG_FUEL_TRIM_1", unit: "%", bytes: 1, decode: ([a]) => ((a - 128) * 100) / 128 },
    { code: "2F", name: "FUEL_LEVEL", unit: "%", bytes: 1, decode: ([a]) => (a * 100) / 255 },
    { code: "42", name: "CONTROL_MODULE_VOLTAGE", unit: "V", bytes: 2, decode: ([a, b]) => (a * 256 + b) / 1000 },
];

const hex2 = (n: number) => n.toString(16).toUpperCase().padStart(2, "0");
const round2 = (n: number) => Math.round(n * 100) / 100;

/** Pull the data bytes out of a reply like "41 0C 1A F8" (headers are off via ATH0). */
function parseBytes(reply: string, pid: string, count: number): number[] | null {
    const prefix = "41" + pid.toUpperCase();
    for (const line of reply.split(/[\r\n]+/)) {
        const hex = line.replace(/\s+/g, "").toUpperCase();
        if (!/^[0-9A-F]+$/.test(hex) || !hex.startsWith(prefix)) continue;
        const data = hex.slice(prefix.length);
        if (data.length < count * 2) continue;
        const bytes: number[] = [];
        for (let i = 0; i < count; i++) bytes.push(parseInt(data.slice(i * 2, i * 2 + 2), 16));
        return bytes;
    }
    return null;
}

/** Ask the car which PIDs it supports (0100, 0120, 0140, 0160 return 32-bit bitmasks). */
export async function getSupportedPids(send: Send): Promise<Set<string>> {
    const supported = new Set<string>();

    for (const base of [0x00, 0x20, 0x40, 0x60]) {
        const pid = hex2(base);
        const bytes = parseBytes(await send("01" + pid), pid, 4);
        if (!bytes) break;

        for (let i = 0; i < 32; i++) {
            // bit i (counting from the top) = PID base + i + 1
            if (bytes[Math.floor(i / 8)] & (0x80 >> (i % 8))) supported.add(hex2(base + i + 1));
        }
        // the last bit says whether the next range exists
        if (!supported.has(hex2(base + 0x20))) break;
    }
    return supported;
}

/** One snapshot of every PID in the table that this car supports. */
export async function readPids(send: Send): Promise<PidReading[]> {
    const supported = await getSupportedPids(send);
    const out: PidReading[] = [];

    for (const def of PIDS) {
        if (!supported.has(def.code)) continue;

        const reply = await send("01" + def.code);
        if (reply === "NOT CONNECTED") break;

        const bytes = parseBytes(reply, def.code, def.bytes);
        out.push({
            pid: def.name,
            value: bytes ? round2(def.decode(bytes)) : null,
            unit: def.unit,
        });
    }
    return out;
}