import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
import bandit_policy_gate as gate  # noqa: E402

POLICY = """
[bandit]
targets = ["DMAIC_V3"]
severity = "medium"
confidence = "medium"
  [bandit.skips]
  B101 = "test files only"
  B603 = "list args"
  [bandit.watch]
  B105 = "hardcoded password string"
  B602 = "shell=True"
"""


def f(rule, path, sev="LOW", conf="HIGH", line=1):
    return {
        "test_id": rule,
        "filename": path,
        "issue_severity": sev,
        "issue_confidence": conf,
        "line_number": line,
    }


@pytest.fixture()
def policy(tmp_path):
    p = tmp_path / "security.toml"
    p.write_text(POLICY, encoding="utf-8")
    return gate.load_policy(p)


@pytest.mark.parametrize(
    "finding, expected",
    [
        (f("B101", "./tests/test_x.py"), "waived_test_only_skip"),
        (f("B101", "./DMAIC_V3/core/state.py"), "report_below_threshold"),
        (
            f("B101", "./DMAIC_V3/core/state.py", sev="MEDIUM", conf="MEDIUM"),
            "block_threshold",
        ),
        (f("B105", "./tests/conftest.py"), "block_watch"),
        (f("B602", "./tools/run.py", sev="HIGH"), "block_watch"),
        (f("B603", "./tools/run.py"), "waived_policy_skip"),
        (f("B310", "./tools/fetch.py", sev="MEDIUM", conf="HIGH"), "block_threshold"),
        (
            f("B310", "./tools/fetch.py", sev="MEDIUM", conf="LOW"),
            "report_below_threshold",
        ),
        (f("B404", "./scripts/a.py"), "report_below_threshold"),
    ],
)
def test_classify_follows_the_governed_policy(policy, finding, expected):
    assert gate.classify(finding, policy) == expected


def test_watch_beats_a_leftover_test_only_skip(policy):
    policy["watch"] = sorted([*policy["watch"], "B101"])
    assert "B101" in policy["skips"]
    assert gate.classify(f("B101", "./tests/test_x.py"), policy) == "block_watch"


def test_policy_and_gate_changes_are_bandit_environment_inputs():
    sys.path.insert(0, str(ROOT / "scripts"))
    import ci_pr_debt_ratchet as ratchet

    policy_path = ".github/security/security.toml"
    assert ratchet.config_tools(policy_path) == ("bandit",)
    assert ratchet.config_tools("scripts/ci/bandit_policy_gate.py") == ("bandit",)
    workflow = (ROOT / ".github/workflows/ci-cd-tests.yml").read_text(encoding="utf-8")
    assert workflow.count(f"- '{policy_path}'") == 2


def test_test_path_recognition():
    for p in [
        "tests/a.py",
        "x/test_b.py",
        "y/c_test.py",
        "conftest.py",
        "a/testing/b.py",
        ".\\tests\\w.py",
    ]:
        assert gate.is_test_path(p), p
    for p in [
        "DMAIC_V3/core/state.py",
        "scripts/contest.py",
        "latest/x.py",
        "tools/attest.py",
    ]:
        assert not gate.is_test_path(p), p


def test_evaluate_counts_and_orders_code_first(policy):
    report = {
        "results": [
            f("B105", "./tests/t.py"),
            f("B602", "./tools/r.py", sev="HIGH"),
            f("B101", "./tests/t.py"),
            f("B404", "./a.py"),
        ]
    }
    d = gate.evaluate(report, policy)
    assert (
        d["raw_findings"] == 4
        and d["blocking_total"] == 2
        and d["blocking_in_code"] == 1
    )
    assert [b["rule"] for b in d["blocking"]] == ["B602", "B105"]
    assert d["classes"] == {
        "block_watch": 2,
        "report_below_threshold": 1,
        "waived_test_only_skip": 1,
    }


def test_main_exit_codes_and_decision_file(tmp_path, capsys):
    pol = tmp_path / "s.toml"
    pol.write_text(POLICY, encoding="utf-8")
    clean = tmp_path / "clean.json"
    clean.write_text(
        json.dumps({"results": [f("B101", "./tests/t.py")]}), encoding="utf-8"
    )
    dirty = tmp_path / "dirty.json"
    dirty.write_text(
        json.dumps({"results": [f("B602", "./tools/r.py", sev="HIGH")]}),
        encoding="utf-8",
    )
    out = tmp_path / "out" / "decision.json"
    assert gate.main([str(clean), "--policy", str(pol)]) == 0
    assert gate.main([str(dirty), "--policy", str(pol), "--out", str(out)]) == 1
    assert json.loads(out.read_text())["blocking"][0]["path"] == "tools/r.py"
    assert "BLOCK B602 HIGH/HIGH tools/r.py:1" in capsys.readouterr().out


def test_fails_closed_on_bad_inputs(tmp_path):
    pol = tmp_path / "s.toml"
    pol.write_text(POLICY, encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert gate.main([str(bad), "--policy", str(pol)]) == 2
    nores = tmp_path / "nores.json"
    nores.write_text("{}", encoding="utf-8")
    assert gate.main([str(nores), "--policy", str(pol)]) == 2
    badpol = tmp_path / "bad.toml"
    badpol.write_text(
        '[bandit]\nseverity="extreme"\nconfidence="medium"\n', encoding="utf-8"
    )
    assert gate.main([str(nores), "--policy", str(badpol)]) == 2
    nopol = tmp_path / "none.toml"
    nopol.write_text("[ruff]\n", encoding="utf-8")
    assert gate.main([str(nores), "--policy", str(nopol)]) == 2


def test_committed_policy_loads_and_keeps_watch_rules():
    p = gate.load_policy(ROOT / ".github" / "security" / "security.toml")
    assert {"B105", "B324", "B602"} <= set(p["watch"])
    assert p["severity"] == "MEDIUM" and p["confidence"] == "MEDIUM"
