"""Source binding — Line S inputs vs the contract numbers (Addendum II rev 146).

contract_values.json holds the numbers of RTM-292, RTM-293, RTM-061 and Table 7
without their text. These tests bind the Line S inputs that cite those
requirements to it. The private project repository checks the numbers against
the contract text.
"""

import json
import re
from pathlib import Path

import yaml

from models.qps_line_s.contract_values import load_contract_values

ROOT = Path(__file__).resolve().parent.parent
LINE_S_DOCS = ROOT / "docs" / "qps_line_s_recovery"


def rtm_292_envelope() -> dict:
    return load_contract_values()["rtm_292"]["envelope"]


def _yaml(name: str) -> dict:
    return yaml.safe_load((LINE_S_DOCS / name).read_text(encoding="utf-8"))


# --- no clause text ---


def test_contract_values_hold_no_sentences():
    def strings(node):
        if isinstance(node, dict):
            return [s for v in node.values() for s in strings(v)]
        if isinstance(node, list):
            return [s for v in node for s in strings(v)]
        return [node] if isinstance(node, str) else []

    values = load_contract_values()
    note = values.pop("note")
    assert note.startswith("Numbers only")
    assert max(len(text.split()) for text in strings(values)) <= 2


# --- RTM-292: QRB.S flow conditions ---


def test_ssot_heat_loads_rtm_292_envelope_matches_contract():
    bound = dict(_yaml("ssot_heat_loads.yaml")["rtm_292_envelope"])
    source = bound.pop("source")
    assert source == "RTM_292"
    assert bound == rtm_292_envelope()


def test_rtm_292_states_no_pressure_ceiling():
    # RTM-292 gives a nominal and a minimum pressure only, so the 1.30 bar
    # ASSUM-PLIMIT ceiling cannot be sourced to it.
    values = load_contract_values()
    assert values["rtm_292"]["states_maximum_pressure"] is False
    assert values["rtm_293"]["holds_rtm_292_minimum"] is True
    plimit = next(
        b
        for b in _yaml("assumptions_register.yaml")["blockers"]
        if b["id"] == "ASSUM-PLIMIT"
    )
    components = plimit["components"]
    assert components[plimit["binding_component"]]["source"] != "RTM-292"
    rtm_sourced = {
        name: c["value"] for name, c in components.items() if c["source"] == "RTM-292"
    }
    assert rtm_sourced == {
        "nominal_return": rtm_292_envelope()["nominal_return_bar"]["value"],
        "min_allowable": rtm_292_envelope()["min_allowable_bar"],
    }


def test_scenario_flows_outside_rtm_292_use_cases():
    # 112 g/s (pre-HP) and 30 g/s (shield-mitigated) are not RTM-292 use cases.
    use_cases = rtm_292_envelope()["use_cases"]
    rtm_flows = {
        use_cases["residual_g_s"],
        use_cases["reheating_nominal_g_s"],
        use_cases["reheating_spike_g_s"],
        use_cases["qve_break_spike_g_s"],
    }
    scenarios = json.loads(
        (ROOT / "models" / "qps_line_s" / "scenarios.json").read_text(encoding="utf-8")
    )
    inflows = {float(c["m_in_g_s"]) for c in scenarios["cases"]}
    assert inflows - rtm_flows == {112.0, 30.0}


# --- RTM-061: failure classes behind REQ-130 / REQ-131 ---


def test_req_130_131_mirror_rtm_061_class_a_and_b():
    rtm = load_contract_values()["rtm_061"]
    assert rtm["mirrored_as"] == {"REQ-130": "A", "REQ-131": "B"}
    holds = {k: v["shield_limit_must_hold"] for k, v in rtm["classes"].items()}
    assert holds == {"A": True, "B": True, "C": False}
    records = json.loads(
        (
            ROOT / "qplant" / "canonical_master" / "attributes" / "requirements.json"
        ).read_text(encoding="utf-8")
    )
    twins = [r["text"] for r in records if r["id"] in rtm["mirrored_as"]]
    # Both contract lines carry the same wording, and so do their generic twins.
    assert len(twins) == 2 and twins[0] == twins[1]


def test_rtm_061_defines_no_numeric_shield_limit():
    assert load_contract_values()["rtm_061"]["shield_limit_k"] is None


def test_table_7_ts_sb_shield_band():
    band = load_contract_values()["table_7_ts_sb"]
    assert band["D"] == {"value_k": 40, "tol_k": 5}
    assert band["E"] == {"value_k": 60, "tol_k": 10}


# --- the HTML entry page mirrors the RTM statuses ---


def test_index_html_statuses_match_rtm_traceability():
    rtm = (LINE_S_DOCS / "rtm_traceability.md").read_text(encoding="utf-8")
    statuses = dict(re.findall(r"^### (.+) status\n\n`([A-Z_]+)`", rtm, re.M))
    page = (LINE_S_DOCS / "index.html").read_text(encoding="utf-8")
    rows = re.findall(
        r"<tr><td>([^<]+)</td><td>.*?</td>\s*<td><span class=\"chip \w+\">"
        r"([A-Z_]+)</span>",
        page,
        re.S,
    )
    shown = {item.replace(" / 131", " / REQ-131"): s for item, s in rows}
    assert shown == statuses
