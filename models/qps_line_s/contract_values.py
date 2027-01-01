"""The contract numbers the Line S model is bound to.

docs/qps_line_s_recovery/contract_values.json holds numbers only. It is derived
in the private project repository from contract Addendum II rev 146; the clause
text stays there. That repository also compares the file on ABACUS main with
the contract, so do not edit it here: a new version comes from there.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

CONTRACT_VALUES_PATH = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "qps_line_s_recovery"
    / "contract_values.json"
)


def load_contract_values(path: Path = CONTRACT_VALUES_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def contract_values_sha256(path: Path = CONTRACT_VALUES_PATH) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
