import json
from pathlib import Path

import pytest

import rule_engine.graph
from rule_engine.graph import load_graph

"""Checks that Neo4j holds exactly what dtc_pid.json says.

dtc_pid.json = what SHOULD be there 
graph        = what IS there, read from Neo4j (asserts test this)

No DTC, cause or rule names are typed in here, so new codes are covered automatically.
For when we bulk seed Neo4j
"""


#dtc_pid.json sits next to graph.py
JSON_PATH = Path(rule_engine.graph.__file__).parent / "dtc_pid.json"


@pytest.fixture(scope="module") #reads neo4j once for the whole file, to avoid time bloat in testing
def graph():
    return load_graph()


@pytest.fixture(scope="module")
def dtc_pid():
    with open(JSON_PATH, encoding="utf-8") as f:
        return json.load(f)


def clause_set(rule):
    clauses = []
    for clause in rule["if"]:
        clauses.append((clause["pid"], clause.get("during") or "", clause["check"], clause["value"]))
    return sorted(clauses)


def test_json_not_empty(dtc_pid):
    #a loop over an empty section would pass without checking anything
    for section in ("conditions", "nodes", "edges", "rules"):
        assert len(dtc_pid[section]) > 0, f"{section} is empty in dtc_pid.json"


def test_nodes(graph, dtc_pid):
    #every DTC and cause exists in neo4j with the same type, name, description, repair tier
    for node_id, expected in dtc_pid["nodes"].items():
        assert node_id in graph["nodes"], f"{node_id} missing from neo4j"
        for field, value in expected.items():
            assert graph["nodes"][node_id].get(field) == value, f"{node_id}: {field} is different"


def test_causes_and_priors(graph, dtc_pid):
    #every cause -> DTC edge exists in neo4j with the same prior
    expected_causes = {}
    for edge in dtc_pid["edges"]:
        cause, dtc = edge["from"], edge["to"]
        expected_causes.setdefault(dtc, set()).add(cause)

        assert cause in graph["causes_of"].get(dtc, []), f"{cause} -> {dtc} missing from neo4j"
        assert graph["prior_of"][(cause, dtc)] == edge["prior"], f"{cause} -> {dtc}: prior is different"

    #the other direction: no leftover causes on our codes from an old seed
    for dtc, causes in expected_causes.items():
        extra = set(graph["causes_of"][dtc]) - causes
        assert not extra, f"{dtc} has causes in neo4j that are not in the json: {extra}"


def test_conditions(graph, dtc_pid):
    #every condition (idle, high_rpm, ...) exists with the same pid, check, value
    for name, expected in dtc_pid["conditions"].items():
        assert name in graph["conditions"], f"{name} missing from neo4j"
        for field, value in expected.items():
            assert graph["conditions"][name].get(field) == value, f"{name}: {field} is different"


def test_rules(graph, dtc_pid):
    #rules_for is grouped by cause, so flatten it to {rule id: rule}
    rules = {}
    for cause, cause_rules in graph["rules_for"].items():
        for rule in cause_rules:
            assert rule["then"]["cause"] == cause, f"{rule['id']} is filed under the wrong cause: {cause}"
            rules[rule["id"]] = rule

    for expected in dtc_pid["rules"]:
        rule_id = expected["id"]
        assert rule_id in rules, f"{rule_id} missing from neo4j"
        rule = rules[rule_id]
        assert rule["explain"] == expected["explain"], f"{rule_id}: explain is different"
        for field, value in expected["then"].items():
            assert rule["then"].get(field) == value, f"{rule_id}: then.{field} is different"
        assert clause_set(rule) == clause_set(expected), f"{rule_id}: if clauses are different"

    #no leftover rules from an old seed
    extra = set(rules) - {r["id"] for r in dtc_pid["rules"]}
    assert not extra, f"rules in neo4j that are not in the json: {extra}"