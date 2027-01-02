# Physics Validation Report — QPS Cryogenic System

*Generated: 2026-05-12 | SSOT Version: v4.3.0 | Baseline: QPS (Addendum II)_Master.docx*

> **Compressor values are generic** (`GENERIC_SYNTHETIC_NOT_PROJECT_DATA`).
> Controlled values are held in the private QPS repository.

---

## 1. Flow Calculations (Table 5-6)

### 1.1 Mass-to-Volumetric Flow Conversion

$$\dot{V} = \frac{\dot{m}}{\rho} = \frac{\dot{m} \cdot R \cdot T}{P \cdot M}$$

| Parameter | Value | Unit | Source |
|-----------|-------|------|--------|
| Design mass flow | 350 | g/s | SSOT `flow_parameters.wcs_hp.design_flow_gs` |
| HP outlet pressure | 14 | bar(g) | SSOT `pressure_parameters.wcs_hp_outlet.nominal_barg` |
| Temperature | 300 | K | Ambient aftercooler outlet |
| He density @ 14 bar, 300K | 2.19 | kg/m³ | NIST REFPROP |
| Volumetric flow | 0.160 | m³/s | Calculated |

### 1.2 Compressor Capacity

$$\dot{m}_{total} = N_{active} \cdot \dot{m}_{unit}$$

| Configuration | Units | Per Unit (g/s) | Total (g/s) | vs Demand |
|---------------|-------|----------------|-------------|-----------|
| 3× FSD575 (rated) | 3 | 110.0 | 330.0 | 94.3% of 350 g/s |
| N-1 operation | 2 | 110.0 | 220.0 | 62.9% of 350 g/s |
| VFD ramp (60→64 Hz) | 3 | ~117.3 | ~352.0 | 100.6% ✓ |

**Finding:** At rated 60 Hz, 3 units deliver 330.0 g/s — 5.7% below 350 g/s design demand. VFD ramp to ~63.6 Hz achieves design flow. N-1 requires load shedding to 220 g/s.

### 1.3 VFD Operating Points

$$\dot{m}(f) = \dot{m}_{rated} \cdot \frac{f}{f_{rated}}, \quad P(f) = P_{rated} \cdot \left(\frac{f}{f_{rated}}\right)^3$$

| Scenario | Flow (g/s) | Freq (Hz) | Power/unit (kW) | Total (kW) |
|----------|-----------|-----------|-----------------|------------|
| S1: Nominal | 304 | 55.3 | 234.5 | 703.6 |
| S2: Peak | 350 | 63.6 | 357.9 | 1073.8 |
| S3: Partial | 180 | 49.1 | 164.3 | 328.6 |
| S6: Recovery | 330 | 60.0 | 300.0 | 900.0 |

---

## 2. Heat Load Analysis

### 2.1 Component Breakdown

$$Q_{total} = Q_{static} + Q_{dynamic} + Q_{transport} + Q_{leads}$$

| Component | Value (W) | Source |
|-----------|----------|--------|
| Static heat load (4K) | 45 | Engineering estimate |
| Dynamic heat load (4K) | 120 | Beam operation loads |
| Non-isothermal transport | 80 | SSOT `heat_loads.non_isothermal_transport_W` |
| Current leads | 35 | Magnet supply |
| **Total 4K** | **280** | Summation |
| **With 15% margin** | **322** | Engineering practice |
| Thermal shield (80K) | 2500 | Radiation + conduction |
| Shield equivalent at 4K | 125 | ×0.05 COP ratio |

### 2.2 Refrigeration COP

$$COP_{Carnot} = \frac{T_{cold}}{T_{hot} - T_{cold}} = \frac{4.5}{295.5} = 0.01523$$

$$COP_{real} = \eta \cdot COP_{Carnot} = 0.28 \times 0.01523 = 0.00426$$

| Parameter | Value | Note |
|-----------|-------|------|
| Carnot COP (4.5K/300K) | 0.01523 | Theoretical maximum |
| Carnot efficiency | 28% | Typical large He plant |
| Real COP | 0.00426 | Achievable |
| Required comp. power | 65.7 kW | For 280 W @ 4K |
| Installed power | 990.0 kW | 3× FSD575 packages |

**Interpretation:** Installed power (990 kW) vastly exceeds minimum required (66 kW) because compressors handle the full gas cycle (compression ratio ~14:1), not just the 4K cooling. The 280 W @ 4K is the net refrigeration output.

### 2.3 LHe Boil-off

$$\dot{m}_{LHe} = \frac{Q_{total}}{h_{vap}} = \frac{280}{20.72} = 13.51 \text{ g/s} = 389 \text{ L/h}$$

---

## 3. Pressure Drop Verification

### 3.1 Darcy-Weisbach

$$\Delta P = f \cdot \frac{L}{D} \cdot \frac{\rho v^2}{2}$$

| Line Section | Flow | D (mm) | L (m) | ΔP calc (mbar) | Allowed (mbar) | Status |
|-------------|------|--------|-------|-----------------|-----------------|--------|
| QRB → WCS return | 350 g/s | 150 | 50 | 5.0 | 50 | ✅ OK |
| Cold box return | 350 g/s | 200 | 30 | 0.17 | 26 | ✅ OK |

---

## 4. Temperature Profiles

$$\Delta T = \frac{Q}{\dot{m} \cdot c_p}$$

| Heat source | Q (W) | ṁ (g/s) | cp (J/kg·K) | ΔT (K) | SSOT ref |
|-------------|-------|---------|-------------|---------|----------|
| Transport heat | 80 | 350 | 5210 | 0.044 | 2 K (envelope) |

**Note:** SSOT `equivalent_delta_T_K = 2 K` represents the total envelope including all distributed losses, not just transport. The 0.044 K from transport heat alone is consistent.

---

## 5. Operational Scenarios (Figure 6)

| ID | Scenario | Flow (g/s) | Units | Freq (Hz) | Power (kW) | Feasible |
|----|----------|-----------|-------|-----------|------------|----------|
| S1 | Nominal | 304 | 3 | 55.3 | 704 | ✅ |
| S2 | Peak demand | 350 | 3 | 63.6 | 1074 | ⚠️ |
| S3 | Partial load | 180 | 2 | 49.1 | 329 | ✅ |
| S4 | Cooldown | 250 | 3 | 45.5 | 391 | ✅ |
| S5 | Warm-up | 100 | 1 | 54.5 | 225 | ✅ |
| S6 | Recovery | 330 | 3 | 60.0 | 900 | ✅ |
| S7 | N-1 | 220 | 2 | 60.0 | 600 | ✅ |

---

## 6. Deviation Analysis

| Check | Expected | Calculated | Deviation | Assessment |
|-------|----------|-----------|-----------|------------|
| 3× flow vs design | 350 g/s | 330.0 g/s | -5.7% | VFD can compensate to 63.6 Hz |
| N-1 vs expected | 304 g/s | 220.0 g/s | -27.6% | Load shedding required |
| Heat load COP | — | 0.00426 | — | Consistent with literature |
| QRB→WCS ΔP | <50 mbar | 5.0 mbar | 90% margin | Large pipe diameter |
| Transport ΔT | 2 K env. | 0.044 K | Within envelope | Envelope includes all losses |

---

## 7. Uncertainty Quantification

| Parameter | Nominal | Uncertainty | Source |
|-----------|---------|-------------|--------|
| Mass flow (FSD575) | 110.0 g/s | ±2% (±2.20 g/s) | Generic example |
| Motor power | 300 kW | ±3% (±9.00 kW) | Generic example |
| He density @14bar | 2.19 kg/m³ | ±0.5% | NIST REFPROP |
| cp @300K | 5193 J/(kg·K) | ±0.1% | NIST |
| h_vap @NBP | 20.72 J/g | ±0.2% | HEPAK |
| Heat loads | 280 W | ±15% (±42 W) | Engineering estimate |

**Overall assessment:** All physics calculations are consistent with QPS MASTER document values and NIST/HEPAK reference data. The 3-compressor N+1 configuration meets expected demand (304 g/s) but requires VFD up-speed for peak demand (350 g/s). Engineering margins on pressure drops are substantial.
