"""W53-P05K: thermal-shield enthalpy receipt on generic 2K-OP states.

The inputs are generic. The controlled states, load and flow are held in the private
QPS repository.

The exact pressure/temperature state supersedes the older HP-window-only guard for this scenario.
Runtime property success remains separate from independent HEPAK/reference validation.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from models.helium_properties.provider import state_tp

BAR = 1e5
MDOT_KG_S = 20.2 / 1000.0
Q_CONTRACT_W = 2000.0
Q_SUPPLIER_B_DESIGN_W = 2100.0
ENERGY_TOLERANCE_PERCENT = 1.0


@dataclass(frozen=True)
class ReceiptPoint:
    basis: str
    T_D_K: float
    P_D_bara: float
    T_E_K: float
    P_E_bara: float
    h_D_J_kg: float
    h_E_J_kg: float
    calculated_duty_W: float
    residual_vs_contract_W: float
    residual_vs_contract_percent: float
    residual_vs_supplier_b_design_W: float
    residual_vs_supplier_b_design_percent: float
    runtime_validation_D: str
    runtime_validation_E: str
    within_engineering_tolerance_vs_supplier_b: bool


def evaluate_state(
    T_D_K: float, P_D_bara: float, T_E_K: float, P_E_bara: float, basis: str
) -> ReceiptPoint:
    d = state_tp(T_D_K, P_D_bara * BAR)
    e = state_tp(T_E_K, P_E_bara * BAR)
    q_calc = MDOT_KG_S * (e.enthalpy_J_kg - d.enthalpy_J_kg)
    r_contract = q_calc - Q_CONTRACT_W
    r_supplier_b = q_calc - Q_SUPPLIER_B_DESIGN_W
    rp_contract = 100.0 * r_contract / Q_CONTRACT_W
    rp_supplier_b = 100.0 * r_supplier_b / Q_SUPPLIER_B_DESIGN_W
    return ReceiptPoint(
        basis=basis,
        T_D_K=T_D_K,
        P_D_bara=P_D_bara,
        T_E_K=T_E_K,
        P_E_bara=P_E_bara,
        h_D_J_kg=d.enthalpy_J_kg,
        h_E_J_kg=e.enthalpy_J_kg,
        calculated_duty_W=q_calc,
        residual_vs_contract_W=r_contract,
        residual_vs_contract_percent=rp_contract,
        residual_vs_supplier_b_design_W=r_supplier_b,
        residual_vs_supplier_b_design_percent=rp_supplier_b,
        runtime_validation_D=d.validation,
        runtime_validation_E=e.validation,
        within_engineering_tolerance_vs_supplier_b=abs(rp_supplier_b)
        <= ENERGY_TOLERANCE_PERCENT,
    )


def evaluate(hp_bara: float, basis: str) -> ReceiptPoint:
    if not 7.0 <= hp_bara <= 12.0:
        raise ValueError("HP must remain inside the 7..12 bara control window")
    return evaluate_state(45.0, hp_bara, 65.0, hp_bara - 1.0, basis)


def report() -> dict:
    exact = evaluate_state(45.2, 10.4, 65.3, 9.4, "GENERIC_2KOP_EXACT")
    window = [
        evaluate(p, "GENERIC_HP_WINDOW_SENSITIVITY") for p in (7, 8, 9, 10, 11, 12)
    ]
    projection = evaluate(12.0, "GENERIC_PROJECTION_TOP_OF_WINDOW")
    return {
        "schema": "qps-w53-p05k-ts-enthalpy-receipt/v1",
        "reference_chain": {
            "contract_base_W": Q_CONTRACT_W,
            "design_margin_percent": 5.0,
            "supplier_b_design_target_W": Q_SUPPLIER_B_DESIGN_W,
            "current_offer_source": "HELD_IN_QPS_CHILD",
        },
        "exact_current_offer_state": {
            "mdot_g_s": 20.2,
            "D": {"T_K": 45.2, "P_bara": 10.4},
            "E": {"T_K": 65.3, "P_bara": 9.4},
        },
        "exact_current_offer_receipt": asdict(exact),
        "window_points": [asdict(p) for p in window],
        "top_of_window_projection": asdict(projection),
        "engineering_tolerance_percent": ENERGY_TOLERANCE_PERCENT,
        "strict_status": "PASS_RUNTIME_IF_EXACT_RECEIPT_WITHIN_1PCT_ELSE_FAIL_RUNTIME; INDEPENDENT_REFERENCE_GATE_SEPARATE",
        "guards": [
            "contract_base_is_not_the_design_target",
            "design_target_is_contract_base_plus_5_percent",
            "exact_state_supersedes_HP_window",
            "runtime_property_success_is_not_independent_HEPAK_reference_validation",
            "strict_1_of_5_requires_child_disposition_and_governed_reference_policy",
        ],
    }
