"""DMAIC CI installs only DMAIC_V3/requirements.txt; it must carry defusedxml."""

from pathlib import Path
import re

REQ = Path(__file__).resolve().parents[1] / "requirements.txt"


def test_dmaic_requirements_declare_defusedxml():
    lines = [
        line.split("#")[0].strip()
        for line in REQ.read_text(encoding="utf-8").splitlines()
    ]
    assert any(re.match(r"^defusedxml\s*>=", line) for line in lines)
