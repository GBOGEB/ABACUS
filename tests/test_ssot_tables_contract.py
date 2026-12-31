"""Drift guard — ssot_tables.py Tables 27/28/29 vs the contract numbers.

ssot_tables.py holds hand-typed copies of contract Addendum II rev 146
App. 11.2 Tables 27-29. contract_values.json holds the same numbers, derived
from the contract in the private project repository, so an edit on either side
fails here.
"""

from dataclasses import asdict

from models.qps_line_s import ssot_tables
from models.qps_line_s.contract_values import (
    contract_values_sha256,
    load_contract_values,
)

CONTRACT_SHA256 = "16b56d57a70034614a8b95ddb92e47aafb0d3328d99a6d9b7e46aa8729ee2779"
# Update together with a new contract_values.json from the private repository.
VALUES_SHA256 = "ee8ef7f5f0f70fc6f047312a7354bdf81ddc89f6374e538a5d2e3b5d004252c4"


def contract_table_29() -> tuple[tuple[float, float, float], ...]:
    rows = load_contract_values()["table_29_enthalpy_t_cold_ts"]
    return tuple(tuple(row) for row in rows)


def table_29_mismatches(mirror, contract) -> list[str]:
    """Row-level differences between a Table 29 mirror and the contract."""
    problems = []
    if len(mirror) != len(contract):
        problems.append(f"row count {len(mirror)} != {len(contract)}")
    for got, want in zip(mirror, contract):
        if got != want:
            problems.append(f"T={want[0]:g} K: mirror {got} != contract {want}")
    return problems


# --- provenance ---


def test_contract_values_are_the_reviewed_file():
    assert contract_values_sha256() == VALUES_SHA256


def test_contract_values_record_their_source():
    source = load_contract_values()["source"]
    assert source["extraction_sha256"] == CONTRACT_SHA256
    assert source["revision"] == 146
    assert CONTRACT_SHA256 in ssot_tables.__doc__


# --- every hand-typed value equals the contract ---


def test_table_27_mass_matches_contract():
    mirror = {k: asdict(v) for k, v in ssot_tables.SSOT_TABLE_27_MASS_KG.items()}
    assert mirror == load_contract_values()["table_27_mass_kg"]


def test_table_28_a_values_match_contract():
    mirror = {k: asdict(v) for k, v in ssot_tables.SSOT_TABLE_28_A_VALUES.items()}
    assert mirror == load_contract_values()["table_28_a_values"]


def test_table_29_enthalpy_matches_contract():
    contract = contract_table_29()
    assert len(contract) == 30
    assert (
        table_29_mismatches(ssot_tables.SSOT_TABLE_29_ENTHALPY_J_PER_KG, contract) == []
    )


# --- the guard itself detects drift ---


def test_table_29_drift_is_reported():
    contract = contract_table_29()
    drifted = list(contract)
    drifted[19] = (100.0, 10413.8, 12096.5)
    problems = table_29_mismatches(tuple(drifted[:-1]), contract)
    row_problem = (
        "T=100 K: mirror (100.0, 10413.8, 12096.5) != contract "
        + "(100.0, 10413.9, 12096.5)"
    )
    assert problems == ["row count 29 != 30", row_problem]


def test_edited_values_file_changes_the_digest(tmp_path):
    from models.qps_line_s.contract_values import CONTRACT_VALUES_PATH

    edited = tmp_path / "contract_values.json"
    text = CONTRACT_VALUES_PATH.read_text(encoding="utf-8")
    edited.write_text(text.replace("10413.9", "10413.8"), encoding="utf-8")
    assert contract_values_sha256(edited) != VALUES_SHA256


# --- the implemented formulas ---


def test_static_heat_loads_implement_table_28_equations():
    # Conduction: a * integral of the steel conductivity. Radiation:
    # a * (T1^4 - T2^4). The private repository checks these forms against the
    # contract equations before it derives the coefficients.
    t_cold, t_ts, t_amb = 2.0, 50.0, 300.0
    for config, a in ssot_tables.SSOT_TABLE_28_A_VALUES.items():
        q = ssot_tables.static_heat_loads_w(config, t_cold, t_ts, t_amb)
        integral_q1 = ssot_tables.integrate_k_signed_w_per_m(t_ts, t_cold)
        integral_q2 = ssot_tables.integrate_k_signed_w_per_m(t_amb, t_ts)
        assert q["q1_cond_w"] == a.q1_cond_a_m * integral_q1
        assert q["q1_rad_w"] == a.q1_rad_a_w_per_k4 * (t_ts**4 - t_cold**4)
        assert q["q2_cond_w"] == a.q2_cond_a_m * integral_q2
        assert q["q2_rad_w"] == a.q2_rad_a_w_per_k4 * (t_amb**4 - t_ts**4)
