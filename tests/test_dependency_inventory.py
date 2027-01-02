"""scripts/ci/dependency_inventory.py: clean targets, and no silent gaps."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "dependency_inventory", ROOT / "scripts" / "ci" / "dependency_inventory.py"
)
di = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(di)


@pytest.fixture(autouse=True)
def no_real_environment(monkeypatch):
    monkeypatch.setattr(di.venv, "create", lambda *_a, **_k: None)


def fake(frozen):
    calls = []

    def run(command):
        calls.append(command)
        return frozen if "freeze" in command else ""

    return run, calls


def test_inventory_installs_the_target_then_freezes_it():
    run, calls = fake("pyyaml==6.0.3\n\nAiohttp==3.14.4\n")
    assert di.inventory(["-r", "requirements.txt"], run) == [
        "Aiohttp==3.14.4",
        "pyyaml==6.0.3",
    ]
    assert calls[0][-2:] == ["-r", "requirements.txt"]
    assert calls[1][-2:] == ["--exclude", "abacus-dow"]


@pytest.mark.parametrize(
    "frozen, message",
    [("", "empty inventory"), ("x @ file:///tmp/x.whl\n", "cannot be matched")],
)
def test_empty_or_unmatchable_inventory_is_refused(frozen, message):
    with pytest.raises(RuntimeError, match=message):
        di.inventory(["."], fake(frozen)[0])


def test_main_writes_every_target_and_stops_on_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(di, "inventory", lambda _arguments: ["a==1"])
    assert di.main(["--out", str(tmp_path / "ok")]) == 0
    assert {p.name for p in (tmp_path / "ok").iterdir()} == {"runtime.txt", "test.txt"}

    def broken(_arguments):
        raise RuntimeError("no resolution")

    monkeypatch.setattr(di, "inventory", broken)
    assert di.main(["--out", str(tmp_path / "bad")]) == 1
    assert "runtime: no resolution" in capsys.readouterr().out


def test_failed_command_reports_its_last_lines():
    with pytest.raises(RuntimeError, match="exited 3"):
        di._run([di.sys.executable, "-c", "import sys; sys.exit(3)"])


def test_targets_exist_and_the_scanner_is_isolated():
    for arguments in di.TARGETS.values():
        for item in arguments:
            assert item.startswith("-") or (ROOT / item).exists()
    workflow = (ROOT / ".github/workflows/ci-cd-tests.yml").read_text("utf-8")
    assert '"$RUNNER_TEMP/safety/bin/pip" install "safety==3.8.1"' in workflow
    assert '"filelock==' not in workflow
    # Check the per-target scan contract rather than a combined scan command.
    safety_step = workflow.split("id: safety\n", 1)[1].split(
        "\n      - name:", 1
    )[0]
    target_list = " ".join(di.TARGETS)
    assert f"for target in {target_list}; do" in safety_step
    assert 'inventory="dependency-inventory/${target}.txt"' in safety_step
    assert 'report="safety-reports/${target}.json"' in safety_step
    assert 'check --json -r "$inventory"' in safety_step
    assert '--inventory "$inventory"' in safety_step
    assert 'exit "$overall"' in safety_step
