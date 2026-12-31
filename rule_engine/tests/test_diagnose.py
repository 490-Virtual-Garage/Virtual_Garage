
import json
from pathlib import Path

import pytest

import rule_engine.graph
from rule_engine.graph import diagnose, load_graph

"""Checks that diagnose() works, using the graph from Neo4j.

Neo4j has to be seeded from the current dtc_pid.json first (CI does this on every run).

1. every rule fires:   loops over the json rules and builds readings that fit each one (automatic)
2. right cause wins:   short rows typed by hand, one per failure pattern
3. output shape:       the fields the frontend relies on
"""

HERE = Path(__file__).parent
JSON_PATH = Path(rule_engine.graph.__file__).parent / "dtc_pid.json"

#loaded here and not in a fixture, because parametrize needs the rules before any test runs
with open(JSON_PATH, encoding="utf-8") as f:
    KB = json.load(f)

every_rule = pytest.mark.parametrize("rule", KB["rules"], ids=lambda rule: rule["id"])


@pytest.fixture(scope="module") #reads neo4j once for the whole file, to avoid time bloat in testing
def graph():
    return load_graph()


# ---------- helpers ----------

def make_capture(dtcs, moments):
    """Build a capture. Each moment is one second of driving: {"RPM": 800, "LONG_FUEL_TRIM_1": 15}"""
    readings = []
    for second, moment in enumerate(moments):
        for pid, value in moment.items():
            readings.append({"t": f"2026-01-01T00:00:{second:02d}+00:00", "pid": pid, "value": value})
    return {
        "dtcs": {"stored": [{"code": dtc} for dtc in dtcs], "pending": []},
        "readings": readings,
    }


def opposite(limit):
    """above 10 -> below 10, and the other way around"""
    return {**limit, "check": "below" if limit["check"] == "above" else "above"}


def pick_value(limits):
    """One number that satisfies every limit, or None if that is impossible."""
    for limit in limits:
        assert limit["check"] in ("above", "below"), f"unsupported check: {limit['check']}"
    low = max((x["value"] for x in limits if x["check"] == "above"), default=None)
    high = min((x["value"] for x in limits if x["check"] == "below"), default=None)
    if low is None:
        return high - 1
    if high is None:
        return low + 1
    return (low + high) / 2 if low < high else None


def moments_for(clauses):
    """Build readings that satisfy every clause: one moment per condition (idle, high_rpm, ...)."""
    names = list(dict.fromkeys(clause["during"] for clause in clauses)) #unique, order kept
    moments = []
    for name in names:
        #being in this condition + what the rule wants to see during it
        limits = [KB["conditions"][name]] + [c for c in clauses if c["during"] == name]

        #stay out of the rule's other conditions, so their readings don't mix
        for other in names:
            if other != name:
                outside = opposite(KB["conditions"][other])
                same_pid = [x for x in limits if x["pid"] == outside["pid"]]
                if pick_value(same_pid + [outside]) is not None:
                    limits.append(outside)

        moment = {"RPM": 1500} #diagnose() needs RPM in every moment, 1500 is not idle and not high_rpm
        for pid in {x["pid"] for x in limits}:
            value = pick_value([x for x in limits if x["pid"] == pid])
            assert value is not None, f"impossible limits on {pid} during {name}, this can never fire"
            moment[pid] = value
        moments.append(moment)
    return moments


def run_rule_alone(graph, rule, moments):
    """Diagnose with only this rule in the graph, so no other rule can change the score."""
    cause = rule["then"]["cause"]
    dtcs = [dtc for dtc, causes in graph["causes_of"].items() if cause in causes]
    assert dtcs, f"{cause} is not a cause of any DTC"
    only_this_rule = {**graph, "rules_for": {cause: [rule]}}
    output = diagnose(only_this_rule, make_capture(dtcs, moments))
    return [result for result in output["causes"] if result["cause"] == cause]


# ---------- 1. every rule fires ----------

@every_rule
def test_rule_fires(graph, rule):
    #readings that fit the rule: it fires and moves the score by its weight, in the right direction
    change = rule["then"]["weight"] if rule["then"]["effect"] == "supports" else -rule["then"]["weight"]
    for result in run_rule_alone(graph, rule, moments_for(rule["if"])):
        prior = graph["prior_of"][(result["cause"], result["dtc"])]
        assert [e["rule_id"] for e in result["evidence"]] == [rule["id"]], "rule did not fire"
        assert result["score"] == pytest.approx(prior + change, abs=0.01)


@every_rule
def test_rule_stays_quiet(graph, rule):
    #break one clause at a time: the rule must not fire
    for i, clause in enumerate(rule["if"]):
        broken = rule["if"][:i] + [opposite(clause)] + rule["if"][i + 1:]
        for result in run_rule_alone(graph, rule, moments_for(broken)):
            prior = graph["prior_of"][(result["cause"], result["dtc"])]
            assert result["evidence"] == [], f"fired even though this clause is false: {clause}"
            assert result["score"] == pytest.approx(prior, abs=0.01)


@every_rule
def test_rule_without_readings(graph, rule):
    #no sensor data: the rule is reported as not checked and the score stays at the prior
    for result in run_rule_alone(graph, rule, []):
        prior = graph["prior_of"][(result["cause"], result["dtc"])]
        assert result["not_checked"] == [rule["id"]]
        assert result["score"] == pytest.approx(prior, abs=0.01)


# ---------- 2. right cause wins ----------
#write these from what a mechanic or repair manual says, not by copying numbers from the json
#This is the one manual part to be updated when knowledge changes

CASES = [
    #(name, dtc, cause that should win, moments)
    ("lean at idle, fine at high rpm", "P0171", "vacuum_leak", [
        {"RPM": 800, "LONG_FUEL_TRIM_1": 16},
        {"RPM": 2500, "LONG_FUEL_TRIM_1": 2},
    ]),
    ("lean everywhere", "P0171", "maf_sensor", [
        {"RPM": 800, "LONG_FUEL_TRIM_1": 16},
        {"RPM": 2500, "LONG_FUEL_TRIM_1": 16},
    ]),
    ("fine at idle, lean under load", "P0171", "fuel_delivery", [
        {"RPM": 800, "ENGINE_LOAD": 25, "LONG_FUEL_TRIM_1": 2},
        {"RPM": 1800, "ENGINE_LOAD": 80, "LONG_FUEL_TRIM_1": 16},
    ]),
    ("purge on, but no vacuum and no reaction", "P0441", "purge_valve_stuck_closed", [
        {"RPM": 800, "EVAPORATIVE_PURGE": 40, "EVAP_VAPOR_PRESSURE": -20, "SHORT_FUEL_TRIM_1": 0},
    ]),
    ("tank under vacuum while purge is off", "P0441", "purge_valve_stuck_open", [
        {"RPM": 800, "EVAPORATIVE_PURGE": 0, "EVAP_VAPOR_PRESSURE": -900, "SHORT_FUEL_TRIM_1": 0},
    ]),
    ("lean while purging, no vacuum", "P0441", "purge_line_leak", [
        {"RPM": 800, "EVAPORATIVE_PURGE": 40, "EVAP_VAPOR_PRESSURE": -20, "SHORT_FUEL_TRIM_1": 14},
    ]),
    ("very rich while purging", "P0441", "canister_saturated", [
        {"RPM": 800, "EVAPORATIVE_PURGE": 40, "EVAP_VAPOR_PRESSURE": -500, "SHORT_FUEL_TRIM_1": -18},
    ]),
]


@pytest.mark.parametrize("name, dtc, expected, moments", CASES, ids=[case[0] for case in CASES])
def test_right_cause_wins(graph, name, dtc, expected, moments):
    causes = diagnose(graph, make_capture([dtc], moments))["causes"]
    scores = {c["cause"]: c["score"] for c in causes}
    assert causes[0]["cause"] == expected, scores
    assert causes[0]["evidence"], "won on its prior alone, no rule fired"
    assert causes[0]["score"] > causes[1]["score"], f"tied for first: {scores}"


# ---------- 3. output shape ----------

def test_output_shape(graph):
    #the fields the frontend reads. If this fails, the frontend has to change too
    output = diagnose(graph, make_capture(["P0171"], [
        {"RPM": 800, "LONG_FUEL_TRIM_1": 16},
        {"RPM": 2500, "LONG_FUEL_TRIM_1": 2},
    ]))


def test_no_dtc(graph):
    output = diagnose(graph, make_capture([], [{"RPM": 800}]))
    assert output == {"status": "no_dtc", "message": "no trouble codes reported", "causes": []}


def test_unknown_dtc(graph):
    #a code we have no knowledge about is reported, not crashed on
    output = diagnose(graph, make_capture(["P9999"], [{"RPM": 800}]))
    assert output["unknown_dtcs"] == ["P9999"]
    assert output["causes"] == []