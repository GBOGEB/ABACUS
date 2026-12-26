"""The DMAIC metrics step must really publish its outputs (#2858)."""

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from scripts.ci import dmaic_commit_metrics as dcm

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "dmaic-commit-metrics.yml"
GOOD = {
    "quality_score": 80.0,
    "phase_scores": {"define": {"score": 100}},
    "escalate": False,
}


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True
        )

    git("init", "-q")
    (tmp_path / "docs").mkdir()
    (tmp_path / "tool.py").write_text("x = 1\n", encoding="utf-8")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "first")
    return tmp_path


def read_outputs(path):
    return dict(
        line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines()
    )


def test_main_writes_the_file_that_the_environment_names(
    repo, tmp_path_factory, monkeypatch
):
    target = tmp_path_factory.mktemp("runner") / "output"
    target.write_text("earlier=1\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(target))
    monkeypatch.chdir(repo)
    assert dcm.main() == 0
    outputs = read_outputs(target)
    assert set(outputs) == {"earlier", *dcm.OUTPUT_NAMES}
    # A repository with no tests must ask for escalation.
    assert outputs["escalate"] == "true"
    assert set(json.loads(outputs["phase_health"])) == set(dcm.PHASES)
    document = json.loads(
        (repo / "docs/api/dmaic_metrics.json").read_text(encoding="utf-8")
    )
    assert str(document["quality_score"]) == outputs["quality_score"]
    assert "not measured" in document["score_basis"]
    assert not (repo / "$GITHUB_OUTPUT").exists()


def test_healthy_metrics_do_not_escalate(tmp_path):
    target = tmp_path / "output"
    dcm.publish_outputs(GOOD, {"GITHUB_OUTPUT": str(target)})
    assert read_outputs(target)["escalate"] == "false"


def test_missing_output_path_is_an_error():
    with pytest.raises(ValueError, match="GITHUB_OUTPUT is not set"):
        dcm.publish_outputs(GOOD, {})


@pytest.mark.parametrize(
    "change",
    [
        {"quality_score": float("nan")},
        {"quality_score": float("inf")},
        {"quality_score": 101},
        {"quality_score": True},
        {"quality_score": None},
        {"escalate": "false"},
        {"phase_scores": None},
    ],
)
def test_unusable_metrics_publish_nothing(tmp_path, change):
    target = tmp_path / "output"
    with pytest.raises(ValueError):
        dcm.publish_outputs({**GOOD, **change}, {"GITHUB_OUTPUT": str(target)})
    assert not target.exists()


def test_workflow_uses_the_script_and_keeps_escalation_off_by_default():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert 'open("$GITHUB_OUTPUT"' not in text
    jobs = yaml.safe_load(text)["jobs"]
    collect = jobs["collect-metrics"]
    step = next(s for s in collect["steps"] if s.get("id") == "metrics")
    assert step["run"] == "python3 scripts/ci/dmaic_commit_metrics.py"
    assert set(collect["outputs"]) == set(dcm.OUTPUT_NAMES)
    assert "vars.DMAIC_ESCALATION_ENABLED == 'true'" in jobs["escalate"]["if"]
