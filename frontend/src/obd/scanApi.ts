import { getAuth } from "firebase/auth";

const API = "http://localhost:8001";

export interface Dtc {
    code: string;
    description: string | null;
}

// ---------- Path A: backend reads the car (python-OBD) ----------

export interface OBDScanResult {
    vehicle: {
        vin: string | null;
        protocol: string;
    };
    readings: {
        rpm: { value: number | null; unit: string | null };
        speed: { value: number | null; unit: string | null };
    };
    dtcs: {
        stored: Dtc[] | null; // null = couldn't read from the car
        pending: Dtc[];
    };
}

async function errorMessage(res: Response): Promise<string> {
    const body = await res.json().catch(() => null);
    // FastAPI validation errors (422) send `detail` as a list, not a string
    return typeof body?.detail === "string" ? body.detail : `Backend error ${res.status}`;
}

export async function submitScan(): Promise<OBDScanResult> {
    const user = getAuth().currentUser;
    if (!user) throw new Error("You must be logged in to scan.");

    const token = await user.getIdToken();

    const res = await fetch(`${API}/obd/scan`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
    });

    if (!res.ok) throw new Error(await errorMessage(res));
    return res.json();
}

// ---------- Path B: browser reads the car (Web Serial), backend decodes ----------

export type ScanKind = "stored" | "pending" | "permanent";

export interface ScanPayload {
    protocol: string;
    scannedAt: string;
    results: Partial<Record<ScanKind, string>>;
}

export interface DecodedDtc {
    code: string;
    status: ScanKind;
    description: string | null; // null until descriptions are passed to decode_scan
}

export async function postScan(payload: ScanPayload): Promise<DecodedDtc[]> {
    const res = await fetch(`${API}/scans`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
    });

    if (!res.ok) throw new Error(await errorMessage(res));
    return res.json();
}