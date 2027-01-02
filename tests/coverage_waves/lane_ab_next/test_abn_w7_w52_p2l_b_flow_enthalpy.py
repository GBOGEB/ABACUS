"""Gap tests for qplant/w52_p2l_b_flow_enthalpy.py (enthalpy receipt, report).

The helium property backend (CoolProp) is absent in CI, so state_tp is replaced
by a deterministic fake; the tests check the module's balance algebra.
"""

from types import SimpleNamespace

import pytest

from tests.coverage_waves.lane_b._l2_loader import load

mod = load("qplant/w52_p2l_b_flow_enthalpy.py", name="abn_w7_w52_p2l")

ENTHALPY = {5.0: 10000.0, 4.0: 20000.0, 290.0: 1500000.0}


@pytest.fixture
def fake_backend(monkeypatch):
    calls = []

    def fake(temperature, pressure):
        calls.append((temperature, pressure))
        label = "FAKE_" + str(temperature) + "_" + str(round(pressure))
        return SimpleNamespace(enthalpy_J_kg=ENTHALPY[temperature], validation=label)

    monkeypatch.setattr(mod, "state_tp", fake)
    return calls


def test_enthalpy_receipt_balance(fake_backend):
    r = mod.enthalpy_receipt(stated_qcell_load_W=4000.0)
    expected_q = 0.009 * 20000.0 + 0.001 * 1500000.0 - 0.010 * 10000.0
    assert r.implied_qcell_enthalpy_gain_W == pytest.approx(expected_q)
    assert r.residual_W == pytest.approx(expected_q - 4000.0)
    assert r.residual_percent_of_stated_load == pytest.approx(
        100.0 * (expected_q - 4000.0) / 4000.0
    )
    assert r.A_h_J_kg == 10000.0
    assert r.B_validation == "FAKE_4.0_3000"
    assert r.strict_energy_residual_status == "RUNTIME_DIAGNOSTIC_NOT_INDEPENDENT_PASS"
    assert r.formal_credit_delta == 0
    temps = [call[0] for call in fake_backend]
    assert temps == [5.0, 4.0, 290.0]
    assert fake_backend[0][1] == pytest.approx(4.0e5)


def test_report_structure(fake_backend):
    rep = mod.report()
    assert rep["schema"] == "qps-w52-p2l-b-flow-enthalpy/v1"
    assert rep["source_anchor"]["page"] == "HELD_IN_QPS_CHILD"
    assert rep["topology"]["B_implied_g_s"] == pytest.approx(9.0)
    assert rep["enthalpy"]["stated_qcell_load_W"] == 200.0
    assert rep["enthalpy"]["W_validation"] == "FAKE_290.0_120000"
    assert "formal_credit_delta_is_zero" in rep["guards"]
    assert len(rep["guards"]) == 4
