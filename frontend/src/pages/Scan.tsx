import { useState } from "react";
import {
    submitScan,
    postScan,
    postCapture,
    buildCapture,
    type OBDScanResult,
    type Dtc,
    type ScanKind,
    type ScanPayload,
    type Diagnosis,
} from "../obd/scanApi";
import { retrieveObdHex } from "../obd/retrieveObdHex";
import { useSerialAdapter } from "../hooks/useSerialAdapter";
import { readPids, type PidReading } from "../obd/pids";

const KINDS: ScanKind[] = ["stored", "pending", "permanent"];

function DtcList({ dtcs, emptyText }: { dtcs: Dtc[] | null; emptyText: string }) {
    if (dtcs === null) return <p>Unavailable (couldn't read from the car)</p>;
    if (dtcs.length === 0) return <p>{emptyText}</p>;
    return (
        <>
            {dtcs.map((dtc) => (
                <div key={dtc.code}>
                    <strong>{dtc.code}</strong>: {dtc.description ?? "No description"}
                </div>
            ))}
        </>
    );
}

function DiagnosisView({ diagnosis, dtcs }: { diagnosis: Diagnosis; dtcs: Dtc[] }) {
    if (diagnosis.status === "no_dtc") return <p>{diagnosis.message}</p>;

    const descriptions = Object.fromEntries(dtcs.map((d) => [d.code, d.description]));

    return (
        <>
            {!!diagnosis.unknown_dtcs?.length && (
                <p>No diagnostic data yet for: {diagnosis.unknown_dtcs.join(", ")}</p>
            )}
            {(diagnosis.dtcs ?? []).map((code) => {
                const causes = diagnosis.causes.filter((c) => c.dtc === code);
                if (causes.length === 0) return null;
                return (
                    <div key={code}>
                        <h3>
                            {code}: {descriptions[code] ?? "No description"}
                        </h3>
                        <p>Potential causes (most likely first):</p>
                        <ol>
                            {causes.map((c) => (
                                <li key={c.cause}>
                                    <strong>{c.name}</strong> (score {c.score}, repair: {c.repair_tier})
                                    {c.evidence.map((ev) => (
                                        <div key={ev.rule_id}>
                                            {ev.explanation} [
                                            {ev.readings
                                                .map((r) => `${r.pid} avg ${r.average?.toFixed(1)} during ${r.during}`)
                                                .join(", ")}
                                            ]
                                        </div>
                                    ))}
                                    {c.not_checked.length > 0 && (
                                        <div>Not checked (no matching data): {c.not_checked.join(", ")}</div>
                                    )}
                                </li>
                            ))}
                        </ol>
                    </div>
                );
            })}
        </>
    );
}

interface SerialResult {
    protocol: string;
    byKind: Record<ScanKind, Dtc[] | null>;
    failures: Partial<Record<ScanKind, string>>;
    readings: PidReading[];
    hex: ScanPayload["results"];
    diagnosis: Diagnosis | null;
    diagnosisError: string | null;
}

export default function Scan() {
    // Path A: backend + python-OBD
    const [scan, setScan] = useState<OBDScanResult | null>(null);
    // Path B: browser Web Serial + backend decoder
    const [serial, setSerial] = useState<SerialResult | null>(null);

    const [error, setError] = useState("");
    const [loading, setLoading] = useState(false);

    const { connect, send, disconnect, connected, log } = useSerialAdapter();

    async function handleScan() {
        setLoading(true);
        setError("");
        setScan(null);
        setSerial(null);

        try {
            setScan(await submitScan());
        } catch (e) {
            setError(e instanceof Error ? e.message : "Scan failed");
        } finally {
            setLoading(false);
        }
    }

    async function handleConnect() {
        setError("");
        try {
            // requestPort() needs a user gesture, so this has to run straight from the click
            await connect();
        } catch (e) {
            setError(e instanceof Error ? e.message : "Couldn't connect to the adapter");
        }
    }

    async function handleSerialScan() {
        if (!connected) {
            setError("Connect the adapter first.");
            return;
        }

        setLoading(true);
        setError("");
        setScan(null);
        setSerial(null);

        try {
            const r = await retrieveObdHex(send);
            if (r.fatal) throw new Error(r.fatal);
            if (!r.payload) {
                throw new Error(`No usable reply from the car: ${JSON.stringify(r.failures)}`);
            }

            const decoded = await postScan(r.payload);

            const byKind = {} as Record<ScanKind, Dtc[] | null>;
            for (const kind of KINDS) {
                byKind[kind] =
                    kind in r.payload.results
                        ? decoded
                              .filter((d) => d.status === kind)
                              .map(({ code, description }) => ({ code, description }))
                        : null;
            }

            const readings = await readPids(send);

            // Diagnosis is a bonus: if the backend rejects it, keep the rest of the scan
            let diagnosis: Diagnosis | null = null;
            let diagnosisError: string | null = null;
            try {
                diagnosis = await postCapture(buildCapture(r.payload.protocol, byKind, readings));
            } catch (e) {
                diagnosisError = e instanceof Error ? e.message : "Diagnosis failed";
            }

            setSerial({
                protocol: r.payload.protocol,
                byKind,
                failures: r.failures,
                readings,
                hex: r.payload.results,
                diagnosis,
                diagnosisError,
            });
        } catch (e) {
            setError(e instanceof Error ? e.message : "Scan failed");
        } finally {
            setLoading(false);
        }
    }

    return (
        <div className="px-1">
            <div className="flex flex-col items-start gap-2">
                <button
                    onClick={connected ? () => disconnect() : handleConnect}
                    disabled={loading}
                >
                    {connected ? "Disconnect" : "Connect"}
                </button>
                <button onClick={handleSerialScan} disabled={loading || !connected}>
                    {loading ? "Scanning..." : "Scan (browser)"}
                </button>
                <button onClick={handleScan} disabled={loading}>
                    {loading ? "Scanning..." : "Scan (server)"}
                </button>
                <span>{connected ? "Adapter connected" : "Adapter not connected"}</span>
            </div>

            {error && <p role="alert">{error}</p>}

            {scan && (
                <div>
                    <h2>Vehicle Information</h2>

                    <p>VIN: {scan.vehicle.vin ?? "Unavailable"}</p>
                    <p>Protocol: {scan.vehicle.protocol}</p>

                    <h2>Live Readings</h2>

                    <p>
                        RPM: {scan.readings.rpm.value ?? "Unavailable"}
                        {scan.readings.rpm.unit ? ` ${scan.readings.rpm.unit}` : ""}
                    </p>

                    <p>
                        Speed: {scan.readings.speed.value ?? "Unavailable"}
                        {scan.readings.speed.unit ? ` ${scan.readings.speed.unit}` : ""}
                    </p>

                    <h2>Stored DTCs</h2>
                    <DtcList dtcs={scan.dtcs.stored} emptyText="No stored codes found." />

                    <h2>Pending DTCs</h2>
                    <DtcList dtcs={scan.dtcs.pending} emptyText="No pending codes found." />
                </div>
            )}

            {serial && (
                <div>
                    <h2>Protocol</h2>
                    <p>{serial.protocol}</p>

                    <h2>Live Readings</h2>
                    {serial.readings.length === 0 ? (
                        <p>No supported PIDs answered.</p>
                    ) : (
                        serial.readings.map((r) => (
                            <p key={r.pid}>
                                {r.pid}: {r.value ?? "Unavailable"}
                                {r.value !== null ? ` ${r.unit}` : ""}
                            </p>
                        ))
                    )}

                    <h2>Stored DTCs</h2>
                    <DtcList dtcs={serial.byKind.stored} emptyText="No stored codes found." />

                    <h2>Pending DTCs</h2>
                    <DtcList dtcs={serial.byKind.pending} emptyText="No pending codes found." />

                    <h2>Permanent DTCs</h2>
                    <DtcList dtcs={serial.byKind.permanent} emptyText="No permanent codes found." />

                    <h2>Diagnosis</h2>
                    {serial.diagnosisError && <p role="alert">{serial.diagnosisError}</p>}
                    {serial.diagnosis && (
                        <DiagnosisView
                            diagnosis={serial.diagnosis}
                            dtcs={Object.values(serial.byKind).flatMap((l) => l ?? [])}
                        />
                    )}

                    <h2>Raw DTC hex</h2>
                    {Object.entries(serial.hex).map(([kind, text]) => (
                        <div key={kind}>
                            <strong>{kind}</strong>
                            <pre>{text || "(empty: NO DATA)"}</pre>
                        </div>
                    ))}

                    {Object.keys(serial.failures).length > 0 && (
                        <p>Some reads failed: {JSON.stringify(serial.failures)}</p>
                    )}
                </div>
            )}

            {log.length > 0 && (
                <details>
                    <summary>Adapter log ({log.length})</summary>
                    <pre>{log.join("\n")}</pre>
                </details>
            )}
        </div>
    );
}