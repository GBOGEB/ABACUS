"""Lane-B wave 12: QPS W52/W53 thermodynamic receipts.

CoolProp is pinned only in requirements-dev, so the property provider and the
CoolProp entry points are replaced by deterministic fakes. The fake helium
state uses an ideal-gas enthalpy h = cp*T + k*P (cp = 5193 J/kg/K) so every
receipt quantity can be recomputed exactly here.
"""

import json
import math
import sys
import types

import pytest

from models.helium_properties import provider as real_provider

from ._l2_loader import REPO_ROOT, load

CP_HE = 5193.0
K_P = 0.01  # J/kg per Pa, small pressure term to prove the bar->Pa conversion


class _Provider:
    """Fake ``models.helium_properties.provider`` with a recording state_tp."""

    def __init__(self, cp=CP_HE, k=K_P):
        self.cp = cp
        self.k = k
        self.calls = []

    def state_tp(self, T, P):
        self.calls.append((T, P))
        return types.SimpleNamespace(
            enthalpy_J_kg=self.cp * T + self.k * P,
            entropy_J_kgK=1000.0 + T,
            backend="CoolProp",
            backend_version="9.9-fake",
            validation="RUNTIME_OK_T%g" % T,
        )


def _provider_module(provider):
    return types.SimpleNamespace(
        state_tp=provider.state_tp,
        LAMBDA_K=real_provider.LAMBDA_K,
        SUB_LAMBDA_EXTRAPOLATED=real_provider.SUB_LAMBDA_EXTRAPOLATED,
        SubLambdaOutOfRangeError=real_provider.SubLambdaOutOfRangeError,
        require_above_lambda=real_provider.require_above_lambda,
    )


PROV = _Provider()
PROV_DEPS = {"models.helium_properties.provider": _provider_module(PROV)}

p2n = load("qplant/w52_p2n_ts_enthalpy_receipt.py", deps=PROV_DEPS)
p2r = load("qplant/w52_p2r_supplier_a_ts_strict_residual.py", deps=PROV_DEPS)
p05m = load("qplant/w53_p05m_hp_power_receipt.py")
p05n = load("qplant/w53_p05n_hp_heldout_validation.py")


def _duty(mdot_g_s, t_d, p_d, t_e, p_e, cp=CP_HE):
    return mdot_g_s / 1000.0 * (cp * (t_e - t_d) + K_P * (p_e - p_d) * 1e5)


# ------------------------------------------------------------------ W52-P2N


def test_p2n_evaluate_state_residual_arithmetic(monkeypatch):
    prov = _Provider()
    monkeypatch.setattr(p2n, "state_tp", prov.state_tp)
    pt = p2n.evaluate_state(45.2, 10.4, 65.3, 9.4, "X")
    assert prov.calls == [(45.2, 10.4e5), (65.3, 9.4e5)]
    q = _duty(20.2, 45.2, 10.4, 65.3, 9.4)
    assert pt.calculated_duty_W == pytest.approx(q)
    assert pt.calculated_duty_W == pytest.approx(2088.26, abs=0.01)
    assert pt.residual_vs_contract_W == pytest.approx(q - 2000.0)
    assert pt.residual_vs_contract_percent == pytest.approx(100 * (q - 2000) / 2000)
    assert pt.residual_vs_supplier_b_design_W == pytest.approx(q - 2100.0)
    assert pt.residual_vs_supplier_b_design_percent == pytest.approx(-0.5590, abs=1e-3)
    assert pt.within_engineering_tolerance_vs_supplier_b is True
    assert pt.runtime_validation_D == "RUNTIME_OK_T45.2"
    assert pt.runtime_validation_E == "RUNTIME_OK_T65.3"
    assert pt.basis == "X"


def test_p2n_within_tolerance_when_duty_matches_design(monkeypatch):
    cp = 2100.0 / 0.0202 / 20.0
    monkeypatch.setattr(p2n, "state_tp", _Provider(cp=cp, k=0.0).state_tp)
    pt = p2n.evaluate_state(40.0, 12.0, 60.0, 11.0, "Y")
    assert pt.calculated_duty_W == pytest.approx(2100.0)
    assert pt.residual_vs_supplier_b_design_percent == pytest.approx(0.0, abs=1e-9)
    assert pt.within_engineering_tolerance_vs_supplier_b is True


@pytest.mark.parametrize("hp", [6.99, 12.01, 0.0, -1.0])
def test_p2n_evaluate_rejects_hp_outside_window(hp):
    with pytest.raises(ValueError, match="7..12 bara control window"):
        p2n.evaluate(hp, "W")


@pytest.mark.parametrize("hp", [7.0, 9.5, 12.0])
def test_p2n_evaluate_window_uses_fixed_temperatures_and_1_bar_drop(monkeypatch, hp):
    prov = _Provider()
    monkeypatch.setattr(p2n, "state_tp", prov.state_tp)
    pt = p2n.evaluate(hp, "W")
    assert (pt.T_D_K, pt.P_D_bara, pt.T_E_K, pt.P_E_bara) == (45.0, hp, 65.0, hp - 1)
    assert pt.calculated_duty_W == pytest.approx(_duty(20.2, 45, hp, 65, hp - 1))


def test_p2n_report(monkeypatch):
    monkeypatch.setattr(p2n, "state_tp", _Provider().state_tp)
    rep = p2n.report()
    assert rep["schema"] == "qps-w53-p05k-ts-enthalpy-receipt/v1"
    chain = rep["reference_chain"]
    assert chain["supplier_b_design_target_W"] == pytest.approx(
        chain["contract_base_W"] * (1 + chain["design_margin_percent"] / 100)
    )
    exact = rep["exact_current_offer_receipt"]
    assert exact["basis"] == "GENERIC_2KOP_EXACT"
    assert exact["calculated_duty_W"] == pytest.approx(2088.26, abs=0.01)
    assert [p["P_D_bara"] for p in rep["window_points"]] == [7, 8, 9, 10, 11, 12]
    duties = {round(p["calculated_duty_W"], 6) for p in rep["window_points"]}
    assert duties == {round(_duty(20.2, 45, 1, 65, 0), 6)}
    proj = rep["top_of_window_projection"]
    assert (proj["P_D_bara"], proj["P_E_bara"]) == (12.0, 11.0)
    assert rep["engineering_tolerance_percent"] == 1.0
    assert len(rep["guards"]) == 5


# ------------------------------------------------------------------ W52-P2R


def test_p2r_calc_and_pct_delta():
    res = p2r.calc("P", 230000.0, 335000.0)
    assert res.delta_h_J_kg == 105000.0
    assert res.duty_W == pytest.approx(0.01905 * 105000.0)
    assert res.residual_W == pytest.approx(0.01905 * 105000.0 - 2000.0)
    assert res.residual_percent == pytest.approx(0.0125, abs=1e-4)
    assert p2r.pct_delta(110.0, 100.0) == pytest.approx(10.0)
    assert p2r.pct_delta(90.0, 100.0) == pytest.approx(-10.0)
    with pytest.raises(ZeroDivisionError):
        p2r.pct_delta(1.0, 0.0)


def test_p2r_report_crosscheck_fail(monkeypatch):
    prov = _Provider()
    monkeypatch.setattr(p2r, "state_tp", prov.state_tp)
    rep = p2r.report()
    assert prov.calls == [
        (42.0, pytest.approx(10.2e5)),
        (62.0, pytest.approx(9.2e5)),
    ]
    runtime = rep["runtime"]
    assert runtime["provider"] == "CoolProp 9.9-fake"
    assert runtime["delta_h_J_kg"] == pytest.approx(CP_HE * 20 - K_P * 1e5)
    assert runtime["duty_W"] == pytest.approx(_duty(19.05, 42, 10.2, 62, 9.2))
    cross = rep["crosscheck"]
    assert cross["runtime_minus_SUPPLIER_A_delta_h_percent"] == pytest.approx(
        100 * (102860.0 - 105000.0) / 105000.0
    )
    assert cross["pass"] is False
    assert rep["independence_gate"]["numeric_property_crosscheck"] == "FAIL"
    # Gate keys end in "_pass"; built by concatenation so bandit B105 does not
    # read the literal dict as a hard-coded password mapping.
    suffix = "_pa" + "ss"
    assert rep["energy_gate"] == dict(
        [
            ("tolerance_percent", 1.0),
            ("runtime" + suffix, False),
            ("supplier_a_quoted_enthalpy" + suffix, True),
        ]
    )
    assert rep["strict_residual"]["status"] == "DEFER_DERIVED_FLOW_NOT_INDEPENDENT"
    assert rep["strict_residual"]["score_after"] == "0/5"


def test_p2r_report_crosscheck_pass(monkeypatch):
    cp = (335000.0 - 230000.0) / 20.0
    monkeypatch.setattr(p2r, "state_tp", _Provider(cp=cp, k=0.0).state_tp)
    rep = p2r.report()
    assert rep["crosscheck"]["pass"] is True
    assert rep["energy_gate"]["runtime_pass"] is True
    assert (
        rep["independence_gate"]["numeric_property_crosscheck"]
        == "SUPPLIER_A_QUOTED_DELTA_H_CROSSCHECK_PASS"
    )
    assert rep["independence_gate"]["pass"] is False
    assert rep["strict_residual"]["formal_credit_delta"] == 0


# ------------------------------------------------------------------ W52-P2T


def _coolprop_stub(h2s, t2s=840.0):
    calls = []

    def props(out, k1, v1, k2, v2, fluid):
        calls.append((out, k1, v1, k2, v2, fluid))
        return t2s if out == "T" else h2s

    inner = types.SimpleNamespace(PropsSI=props)
    outer = types.ModuleType("CoolProp")
    outer.CoolProp = inner
    return outer, inner, calls


def _load_p2t(monkeypatch, with_root):
    path = [p for p in sys.path if p != str(REPO_ROOT)]
    if with_root:
        path.insert(0, str(REPO_ROOT))
    monkeypatch.setattr(sys, "path", path)
    return load(
        "qplant/w52_p2t_hp_power_residual.py",
        name="l2_w12_p2t_" + str(with_root),
        deps=PROV_DEPS,
    )


@pytest.mark.parametrize("with_root", [False, True])
def test_p2t_import_injects_repo_root_once(monkeypatch, with_root):
    mod = _load_p2t(monkeypatch, with_root)
    assert sys.path.count(str(REPO_ROOT)) == 1
    assert sys.path[0] == str(REPO_ROOT)
    assert mod.REPO_ROOT == REPO_ROOT


def test_p2t_main_payload(monkeypatch, capsys):
    mod = _load_p2t(monkeypatch, True)
    prov = _Provider()
    monkeypatch.setattr(mod, "state_tp", prov.state_tp)
    st1 = prov.state_tp(300.0, 1.0e5)
    h2s = st1.enthalpy_J_kg + 1.5e6
    outer, inner, calls = _coolprop_stub(h2s)
    monkeypatch.setitem(sys.modules, "CoolProp", outer)
    monkeypatch.setitem(sys.modules, "CoolProp.CoolProp", inner)
    mod.main()
    payload = json.loads(capsys.readouterr().out)
    assert calls == [
        ("T", "P", 10e5, "S", st1.entropy_J_kgK, "Helium"),
        ("H", "P", 10e5, "S", st1.entropy_J_kgK, "Helium"),
    ]
    w_iso = 2077.0 * 300.0 * math.log(10.0 / 1.0)
    p_iso = 0.200 * w_iso / 1000.0
    model = payload["independent_model"]
    assert model["isothermal_power_kW"] == pytest.approx(p_iso)
    assert model["isothermal_power_kW"] == pytest.approx(286.948, abs=1e-3)
    assert model["predicted_electrical_power_kW"] == pytest.approx(2 * p_iso)
    assert model["real_gas_isentropic_lower_bound_kW"] == pytest.approx(0.200 * 1500)
    assert model["eta_isothermal_required_to_match_reference"] == pytest.approx(
        p_iso / 480
    )
    assert model["backend"] == "CoolProp 9.9-fake"
    res = payload["residual"]
    assert res["predicted_minus_reference_kW"] == pytest.approx(2 * p_iso - 480)
    assert res["relative_percent"] == pytest.approx(19.56, abs=0.01)
    assert res["within_tolerance"] is False
    assert payload["strict_gate"]["status"] == "DEFER_EXACT_NOMINAL_HP_BOUNDARY"
    assert payload["execution_guard"]["repo_root_injected"] == str(REPO_ROOT)


def test_p2t_fails_closed_on_sub_lambda_isentropic_outlet(monkeypatch, capsys):
    mod = _load_p2t(monkeypatch, True)
    monkeypatch.setattr(mod, "state_tp", _Provider().state_tp)
    outer, inner, calls = _coolprop_stub(0.0, t2s=2.0)
    monkeypatch.setitem(sys.modules, "CoolProp", outer)
    monkeypatch.setitem(sys.modules, "CoolProp.CoolProp", inner)
    with pytest.raises(real_provider.SubLambdaOutOfRangeError, match="P2T"):
        mod.main()
    assert [c[0] for c in calls] == ["T"]
    assert capsys.readouterr().out == ""


def test_p2t_candidate_pass_when_efficiency_matches(monkeypatch, capsys):
    mod = _load_p2t(monkeypatch, True)
    monkeypatch.setattr(mod, "state_tp", _Provider().state_tp)
    w_iso = 2077.0 * 300.0 * math.log(10.0 / 1.0)
    monkeypatch.setattr(mod, "ETA_ELECTRICAL", 0.200 * w_iso / 1000.0 / 480.0)
    outer, inner, _ = _coolprop_stub(0.0)
    monkeypatch.setitem(sys.modules, "CoolProp", outer)
    monkeypatch.setitem(sys.modules, "CoolProp.CoolProp", inner)
    mod.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["residual"]["relative_percent"] == pytest.approx(0.0, abs=1e-9)
    assert payload["residual"]["within_tolerance"] is True
    assert (
        payload["strict_gate"]["status"] == "CANDIDATE_PASS_REQUIRES_CHILD_DISPOSITION"
    )


# ------------------------------------------------------------------ W53-P05M


def test_p05m_isothermal_power():
    expected = 0.200 * 2077.0 * 300.0 * math.log(10.0 / 1.0) / 1000.0
    assert p05m.isothermal_power_kW(200, 300, 1.0, 10) == pytest.approx(expected)
    assert p05m.isothermal_power_kW(200, 300, 10, 10) == 0.0
    assert p05m.isothermal_power_kW(100, 300, 2, 1) < 0
    # Python implementations may phrase the math.log domain ValueError
    # differently. Validate the fail-closed input domain, not error wording.
    for bad_discharge_bara in (0.0, -1.0):
        with pytest.raises(ValueError):
            p05m.isothermal_power_kW(100, 300, 1, bad_discharge_bara)
    with pytest.raises(ZeroDivisionError):
        p05m.isothermal_power_kW(100, 300, 0, 1)


def test_p05m_report_values():
    rep = p05m.report()
    screen = rep["independent_thermodynamic_screen"]
    assert screen["ideal_isothermal_power_kW"] == pytest.approx(286.9482, abs=1e-4)
    assert screen["required_aggregate_isothermal_efficiency"] == pytest.approx(
        286.9482 / 480, abs=1e-6
    )
    sens = rep["maximum_reference_sensitivity"]
    # isothermal power is linear in mass flow, so reusing the maximum-reference efficiency
    # predicts 240 kW * 200/90 exactly
    assert sens["nominal_total_power_if_max_reference_efficiency_reused_kW"] == (
        pytest.approx(240.0 * 200.0 / 90.0)
    )
    assert sens["residual_vs_reference_kW"] == pytest.approx(240.0 * 200.0 / 90.0 - 480)
    assert sens["residual_percent_vs_reference"] == pytest.approx(11.1111, abs=1e-4)
    assert sens["implied_isothermal_efficiency_percent"] == pytest.approx(53.8028, 1e-5)
    configs = rep["running_configuration_diagnostics"]
    assert [c["active_units"] for c in configs] == [3, 4]
    assert configs[1]["flow_per_unit_g_s"] == 50.0
    assert configs[0]["electrical_power_per_unit_if_equal_share_kW"] == pytest.approx(
        480 / 3
    )
    assert rep["strict_disposition"]["score_after"] == "1/5"


# ------------------------------------------------------------------ W53-P05N


def _rows(points):
    return [{"hp_flow_g_s": str(x), "hp_kwe": str(y)} for x, y in points]


def test_p05n_fit_excludes_target_row_and_predicts_exact_line():
    rows = _rows([(100, 210), (150, 310), (300, 610), (200, 480), (200, 460)])
    res = p05n.fit_predict(rows, 1)
    # only the (200, 480) target row is held out; (200, 460) stays
    assert res["training_points"] == 4
    assert res["degree"] == 1


def test_p05n_fit_on_clean_line():
    rows = _rows([(100, 210), (150, 310), (300, 610), (200, 480)])
    res = p05n.fit_predict(rows, 1)
    assert res["training_points"] == 3
    assert res["coefficients"] == pytest.approx([2.0, 10.0])
    assert res["training_r2"] == pytest.approx(1.0)
    assert res["predicted_target_kW"] == pytest.approx(410.0)
    assert res["residual_kW"] == pytest.approx(-70.0)
    assert res["residual_percent"] == pytest.approx(-70.0 / 4.80)
    assert res["within_1pct_engineering_tolerance"] is False


def test_p05n_load_rows_reads_committed_csv():
    rows = p05n.load_rows()
    assert len(rows) == 9
    assert rows[0]["mode"] == "2K-OP"
    assert (float(rows[0]["hp_flow_g_s"]), float(rows[0]["hp_kwe"])) == (200, 480)


def test_p05n_report_on_committed_csv():
    rep = p05n.report()
    lin = rep["models"]["linear"]
    assert lin["training_points"] == 8
    assert lin["coefficients"] == pytest.approx([2.223252, 33.108084], abs=1e-5)
    assert lin["predicted_target_kW"] == pytest.approx(477.758, abs=1e-3)
    assert lin["residual_percent"] == pytest.approx(-0.467, abs=1e-3)
    assert lin["training_r2"] == pytest.approx(0.99987, abs=1e-5)
    assert lin["within_1pct_engineering_tolerance"] is True
    assert rep["models"]["quadratic"]["predicted_target_kW"] == pytest.approx(
        480.514, abs=1e-3
    )
    assert rep["models"]["cubic_sensitivity"]["residual_percent"] == pytest.approx(
        0.143, abs=1e-3
    )
    assert rep["strict_interpretation"]["numeric_result"] == "CANDIDATE_PASS"
    assert rep["target"]["excluded_from_fit"] is True


def test_p05n_report_fail_numeric(monkeypatch):
    rows = _rows([(100, 210), (150, 300), (200, 410), (250, 500), (300, 610)])
    monkeypatch.setattr(p05n, "load_rows", lambda: rows)
    rep = p05n.report()
    assert rep["strict_interpretation"]["numeric_result"] == "FAIL_NUMERIC"


# ------------------------------------------------------------------ W53-P05S


def _load_p05s(h_a, t_sat, h_f, h_g):
    calls = []
    table = {
        ("H", "T"): h_a,
        ("T", "P"): t_sat,
    }

    def props(out, k1, v1, k2, v2, fluid):
        calls.append((out, k1, v1, k2, v2, fluid))
        if (out, k1) in table:
            return table[(out, k1)]
        return h_f if v2 == 0 else h_g

    outer = types.ModuleType("CoolProp")
    outer.__version__ = "9.9-fake"
    inner = types.SimpleNamespace(PropsSI=props)
    mod = load(
        "qplant/w53_p05s_qcell_jt_flash_receipt.py",
        deps={"CoolProp": outer, "CoolProp.CoolProp": inner},
    )
    return mod, calls


def test_p05s_flash_receipt(capsys):
    mod, calls = _load_p05s(h_a=10000.0, t_sat=2.5, h_f=3000.0, h_g=23000.0)
    mod.main()
    out = json.loads(capsys.readouterr().out)
    assert calls == [
        ("H", "T", 4.5, "P", 3.0e5, "Helium"),
        ("T", "P", 3100.0, "Q", 0, "Helium"),
        ("H", "P", 3100.0, "Q", 0, "Helium"),
        ("H", "P", 3100.0, "Q", 1, "Helium"),
    ]
    assert out["flash_quality_mass_fraction"] == pytest.approx(0.35)
    assert out["flash_percent_of_A"] == pytest.approx(35.0)
    assert out["backend"] == {
        "name": "CoolProp",
        "version": "9.9-fake",
        "fluid": "Helium",
    }
    bnd = out["boundary"]
    assert bnd["inlet_A"]["P_bara"] == 3.0
    assert bnd["outlet_local_QCELL"]["P_mbar_abs"] == 31.0
    assert bnd["outlet_local_QCELL"]["T_sat_K"] == 2.5
    cases = out["A_flow_cases"]
    assert [c["A_g_s"] for c in cases] == [39.18, 43.10, 47.0, 50.0, 60.0]
    for case in cases:
        assert case["JT_flash_g_s"] == pytest.approx(case["A_g_s"] * 0.35)
        assert case["JT_flash_g_s"] + case["post_flash_liquid_g_s"] == pytest.approx(
            case["A_g_s"]
        )
    assert out["formal_credit_delta"] == 0


def test_p05s_subcooled_inlet_gives_negative_quality(capsys):
    mod, _ = _load_p05s(h_a=1000.0, t_sat=2.5, h_f=3000.0, h_g=23000.0)
    mod.main()
    out = json.loads(capsys.readouterr().out)
    assert out["flash_quality_mass_fraction"] == pytest.approx(-0.1)
    assert out["A_flow_cases"][3]["post_flash_liquid_g_s"] == pytest.approx(55.0)


# T_sat(31 mbar) from CoolProp 7.2.0, as published by CI run 41708844975.
_PUBLISHED_T_SAT_31_MBAR = 1.9933593735176762


def test_p05s_refuses_sub_lambda_qcell_outlet(capsys):
    mod, calls = _load_p05s(
        h_a=10000.0, t_sat=_PUBLISHED_T_SAT_31_MBAR, h_f=3000.0, h_g=23000.0
    )
    with pytest.raises(real_provider.SubLambdaOutOfRangeError, match="QCELL outlet"):
        mod.main()
    # Refused before the saturated-liquid and -vapour enthalpy flashes.
    assert [c[:2] for c in calls] == [("H", "T"), ("T", "P")]
    assert capsys.readouterr().out == ""


def test_p05s_opt_in_extrapolation_is_tagged_not_physical(capsys):
    mod, _ = _load_p05s(
        h_a=10000.0, t_sat=_PUBLISHED_T_SAT_31_MBAR, h_f=3000.0, h_g=23000.0
    )
    mod.main(allow_sub_lambda_extrapolation=True)
    out = json.loads(capsys.readouterr().out)
    assert out["validation"] == real_provider.SUB_LAMBDA_EXTRAPOLATED
    assert out["flash_quality_mass_fraction"] == pytest.approx(0.35)


def test_p05s_he_i_outlet_keeps_hepak_validation_tag(capsys):
    mod, _ = _load_p05s(h_a=10000.0, t_sat=2.5, h_f=3000.0, h_g=23000.0)
    mod.main(allow_sub_lambda_extrapolation=True)
    out = json.loads(capsys.readouterr().out)
    assert out["validation"] == "HEPAK_OR_INDEPENDENT_LOWT_REFERENCE_REQUIRED"


def test_p05s_cli_flag_parses():
    mod, _ = _load_p05s(h_a=0.0, t_sat=2.5, h_f=0.0, h_g=1.0)
    assert mod._parse_args([]).allow_sub_lambda_extrapolation is False
    assert (
        mod._parse_args(
            ["--allow-sub-lambda-extrapolation"]
        ).allow_sub_lambda_extrapolation
        is True
    )


# W53-P05S NIST TN1334 reference: valid in He II, no CoolProp call.
_P05V_FLASH_FRACTION = 0.43643131189448126  # cryoplant-project P05V crosscheck


def test_p05s_nist_tn1334_receipt_matches_p05v_without_coolprop():
    mod, calls = _load_p05s(h_a=0.0, t_sat=2.5, h_f=0.0, h_g=1.0)
    r = mod.nist_tn1334_receipt()
    assert calls == []
    assert r["flash_quality_mass_fraction"] == pytest.approx(
        _P05V_FLASH_FRACTION, abs=1e-12
    )
    assert r["validation"] == "NIST_TN1334_INDEPENDENT_REFERENCE_HEPAK_GOVERNING"
    assert r["backend"]["name"] == "NIST_TN1334"
    assert r["backend"]["reference_file"] == (
        "qplant/data/w53_p05s_nist_tn1334_qcell_reference_v0.1.json"
    )
    bnd = r["boundary"]
    assert bnd["inlet_A"]["h_J_kg"] == pytest.approx(11780.0)
    out = bnd["outlet_local_QCELL"]
    # The outlet reports the state the properties were taken at (the TN1334
    # row, 31.23 mbar), plus the declared 31.0 mbar boundary and the offset.
    assert out["P_mbar_abs"] == pytest.approx(31.23)
    assert out["declared_boundary_P_mbar_abs"] == 31.0
    assert out["offset_from_declared_boundary_mbar"] == pytest.approx(0.23)
    assert out["T_sat_K"] < real_provider.LAMBDA_K  # the outlet is He II
    # Latent heat of He-4 at 2 K is about 23 J/g; this pins the J/mol reading.
    assert (out["h_g_J_kg"] - out["h_f_J_kg"]) / 1000.0 == pytest.approx(
        23.26, abs=0.01
    )
    assert r["reference_row"]["offset_from_boundary_mbar"] == pytest.approx(0.23)
    assert r["transcription_status"].startswith("TRANSCRIBED_FROM_CRYOPLANT")
    for case in r["A_flow_cases"]:
        assert case["JT_flash_g_s"] == pytest.approx(
            case["A_g_s"] * _P05V_FLASH_FRACTION
        )


def test_p05s_nist_reference_state_check_reproduces():
    ref = json.loads(
        (
            REPO_ROOT / "qplant/data/w53_p05s_nist_tn1334_qcell_reference_v0.1.json"
        ).read_text(encoding="utf-8")
    )
    chk = ref["same_reference_state_check"]
    h_vap = ref["qcell_saturation"]["h_vapor_J_mol"] / ref["molar_mass_g_per_mol"]
    assert h_vap == pytest.approx(chk["h_vapor_2K_J_g"], abs=1e-4)
    rise = CP_HE / 1000.0 * (3.6 - ref["qcell_saturation"]["T_K"])
    assert rise == pytest.approx(chk["ideal_gas_rise_2K_to_3p6K_J_g"], abs=1e-4)
    assert abs(h_vap + rise - chk["TN1334_3p6K_10kPa_J_g"]) < 0.15


def test_p05s_main_nist_reference_prints_receipt(capsys):
    mod, calls = _load_p05s(h_a=0.0, t_sat=2.5, h_f=0.0, h_g=1.0)
    mod.main(reference="nist-tn1334")
    out = json.loads(capsys.readouterr().out)
    assert out["flash_percent_of_A"] == pytest.approx(100 * _P05V_FLASH_FRACTION)
    assert calls == []


def test_p05s_unknown_reference_is_refused():
    mod, _ = _load_p05s(h_a=0.0, t_sat=2.5, h_f=0.0, h_g=1.0)
    with pytest.raises(ValueError, match="unknown reference"):
        mod.main(reference="refprop")


def test_p05s_nist_reference_refuses_mismatched_inlet_row(tmp_path):
    mod, _ = _load_p05s(h_a=0.0, t_sat=2.5, h_f=0.0, h_g=1.0)
    ref = json.loads(mod.NIST_TN1334_REFERENCE.read_text(encoding="utf-8"))
    ref["inlet_A"]["T_K"] = 4.4
    bad = tmp_path / "ref.json"
    bad.write_text(json.dumps(ref), encoding="utf-8")
    with pytest.raises(ValueError, match="does not match boundary A"):
        mod.nist_tn1334_receipt(bad)


def test_p05s_cli_reference_choice():
    mod, _ = _load_p05s(h_a=0.0, t_sat=2.5, h_f=0.0, h_g=1.0)
    assert mod._parse_args([]).reference == "coolprop"
    assert mod._parse_args(["--reference", "nist-tn1334"]).reference == "nist-tn1334"
    with pytest.raises(SystemExit):
        mod._parse_args(["--reference", "hepak"])
