/**
 * FILE OVERVIEW
 * Backend API client for OBD-II scanning.
 *
 * Path A (main): browser reads the car over Web Serial, POST /scans decodes
 * the raw hex into DTCs.
 * Path B (local dev): backend reads the car via python-OBD, POST /obd/scan
 * (requires a Firebase login).
 */

import type { PidReading } from "./pids";

const API = "http://localhost:8001";

export interface Dtc {
    code: string;
    description: string | null;
}

async function errorMessage(res: Response): Promise<string> {
    const body = await res.json().catch(() => null);
    // FastAPI validation errors (422) send `detail` as a list, not a string
    return typeof body?.detail === "string" ? body.detail : `Backend error ${res.status}`;
}

// ---------- Scan: browser reads the car (Web Serial), backend decodes ----------

export type ScanKind = "stored" | "pending" | "permanent";

export interface ScanPayload {
    protocol: string;
    scannedAt: string;
    results: Partial<Record<ScanKind, string>>;
}

export interface DecodedDtc {
    code: string;
    status: ScanKind;
    description: string | null; // null for codes that aren't in the knowledge base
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

// ---------- Diagnosis (rule engine behind POST /captures) ----------

export interface DiagnosisCause {
    dtc: string;
    cause: string;
    name: string;
    repair_tier: string;
    score: number;
    evidence: {
        rule_id: string;
        explanation: string;
        readings: { pid: string; during: string; average: number | null }[];
    }[];
    not_checked: string[];
}

export interface Diagnosis {
    status: "ok" | "no_dtc";
    message?: string;
    dtcs?: string[];
    unknown_dtcs?: string[];
    causes: DiagnosisCause[];
}

/** Shape a browser scan like capture.py's output so /captures can diagnose it. */
export function buildCapture(
    protocol: string,
    byKind: Record<ScanKind, Dtc[] | null>,
    readings: PidReading[],
) {
    // "+00:00" instead of "Z": Python < 3.11's fromisoformat rejects "Z"
    const t = new Date().toISOString().replace("Z", "+00:00");
    return {
        session: {
            session_id: crypto.randomUUID(),
            vehicle: "Web Serial scan",
            protocol,
            started_at: t,
            ended_at: t,
        },
        supported_pids: readings.map((r) => r.pid),
        dtcs: { stored: byKind.stored ?? [], pending: byKind.pending ?? [] },
        readings: readings
            .filter((r) => r.value !== null)
            .map((r) => ({ t, pid: r.pid, value: r.value, unit: r.unit })),
    };
}

import { getAuth } from "firebase/auth";

export async function postCapture(capture: unknown): Promise<Diagnosis> {
    const user = getAuth().currentUser;
    if (!user) throw new Error("You must be logged in to scan.");
    const token = await user.getIdToken();

    const res = await fetch(`${API}/captures`, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(capture),
    });

    if (!res.ok) throw new Error(await errorMessage(res));
    return res.json();
}