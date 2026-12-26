"""The DMAIC metrics step must publish its three job outputs or fail (#2858)."""

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "dmaic_metrics_outputs.py"
WORKFLOW = ROOT / ".github" / "workflows" / "dmaic-commit-metrics.yml"
spec = importlib.util.spec_from_file_location("dmaic_metrics_outputs", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

GOOD = {
    "quality_score": 80.0,
    "phase_scores": {"define": {"files": 3, "score": 15, "weight": 20}},
    "escalate": False,
}


def run(tmp_path, metrics, *, output=True):
    source, target = tmp_path / "metrics.json", tmp_path / "out"
    source.write_text(json.dumps(metrics), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_OUTPUT"}
    if output:
        env["GITHUB_OUTPUT"] = str(target)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(source)],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )
    lines = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    return result, lines


def test_exactly_three_outputs_reach_the_named_file(tmp_path):
    result, lines = run(tmp_path, GOOD)
    assert result.returncode == 0, result.stdout + result.stderr
    values = dict(line.split("=", 1) for line in lines)
    assert list(values) == ["quality_score", "phase_health", "escalate"]
    assert (values["quality_score"], values["escalate"]) == ("80.0", "false")
    assert json.loads(values["phase_health"]) == GOOD["phase_scores"]
    assert not (tmp_path / "$GITHUB_OUTPUT").exists()


def test_escalation_is_published_and_visible(tmp_path):
    result, lines = run(tmp_path, dict(GOOD, quality_score=12, escalate=True))
    assert result.returncode == 0 and "escalate=true" in lines
    assert "::warning::" in result.stdout


def test_missing_output_path_fails(tmp_path):
    result, lines = run(tmp_path, GOOD, output=False)
    assert result.returncode == 1 and lines == []


@pytest.mark.parametrize(
    "change",
    [
        {"quality_score": float("nan")},
        {"quality_score": float("inf")},
        {"quality_score": -1},
        {"quality_score": 101},
        {"quality_score": "80"},
        {"quality_score": True},
        {"quality_score": None},
        {"phase_scores": {}},
        {"phase_scores": {"define": {"score": float("nan")}}},
        {"escalate": "false"},
    ],
)
def test_bad_metrics_fail_without_partial_output(tmp_path, change):
    result, lines = run(tmp_path, {**GOOD, **change})
    assert result.returncode == 1 and lines == []
    assert "::error::" in result.stdout


def test_non_object_and_unreadable_metrics_fail(tmp_path):
    assert run(tmp_path, [1])[0].returncode == 1
    env = {"GITHUB_OUTPUT": str(tmp_path / "out2")}
    assert mod.main([str(tmp_path / "absent.json")], env) == 1
    assert mod.main([], env) == 2


def test_text_cannot_inject_a_fourth_output():
    phases = {"define\nescalate=true": {"score": 1}}
    outputs = mod.step_outputs(dict(GOOD, phase_scores=phases))
    assert all("\n" not in value for value in outputs.values())


def test_workflow_uses_the_script_and_keeps_escalation_opt_in():
    text = WORKFLOW.read_text(encoding="utf-8")
    jobs = yaml.safe_load(text)["jobs"]
    assert not re.search(r"open\(\s*[\"']\$", text)
    steps = jobs["collect-metrics"]["steps"]
    step = next(item for item in steps if item.get("id") == "metrics")
    assert "scripts/dmaic_metrics_outputs.py docs/api/dmaic_metrics.json" in step["run"]
    assert "vars.DMAIC_ESCALATION_ENABLED == 'true'" in jobs["escalate"]["if"]
    assert jobs["confirm-outputs"]["permissions"] == {}
