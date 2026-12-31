"""The hard-zero Flake8 check must fail on a new finding, a stale exemption and a broken run."""

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "flake8_hard_zero.py"
spec = importlib.util.spec_from_file_location("flake8_hard_zero", SCRIPT)
hz = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hz)

LINE = "./pkg/a.py:3:5: E731 do not assign a lambda expression, use a def"


def test_clean_scan_passes():
    assert hz.evaluate([], {}) == []


def test_new_finding_fails():
    assert hz.evaluate([LINE], {}) == [LINE]


def test_exact_exemption_passes_but_one_more_fails():
    exempt = {("pkg/a.py", "E731"): 1}
    assert hz.evaluate([LINE], exempt) == []
    assert len(hz.evaluate([LINE, LINE.replace(":3:", ":9:")], exempt)) == 2


def test_exemption_covers_only_its_own_code_and_file():
    exempt = {("pkg/a.py", "E731"): 1}
    other = "./pkg/b.py:1:1: E731 do not assign a lambda expression, use a def"
    assert hz.evaluate([LINE, other], exempt) == [other]


def test_stale_exemption_fails():
    assert "stale" in hz.evaluate([], {("pkg/a.py", "E731"): 1})[0]


def test_unreadable_output_is_an_error():
    with pytest.raises(RuntimeError, match="unreadable"):
        hz.evaluate(["Traceback (most recent call last):"], {})


@pytest.mark.parametrize("code, out", [(2, ""), (1, ""), (0, LINE)])
def test_broken_flake8_run_is_never_a_pass(monkeypatch, tmp_path, code, out):
    def fake(root, report):
        report.write_text(out, encoding="utf-8")
        return code

    monkeypatch.setattr(hz, "run_flake8", fake)
    assert hz.main(["--root", str(tmp_path)]) == 2


def test_missing_flake8_is_never_a_pass(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "flake8.main.cli", None)
    assert hz.main(["--root", str(tmp_path)]) == 2


def test_plugin_crash_is_never_a_pass(monkeypatch, tmp_path):
    checker = pytest.importorskip("flake8.checker")
    from flake8.exceptions import PluginExecutionFailed

    def crash(self):
        raise PluginExecutionFailed("a.py", "pyflakes", ValueError("boom"))

    monkeypatch.setattr(checker.Manager, "run", crash)
    (tmp_path / "a.py").write_text("X = 1\n", encoding="utf-8")
    assert hz.main(["--root", str(tmp_path)]) == 2


def test_real_scan_ignores_noqa_and_local_config(monkeypatch, tmp_path):
    pytest.importorskip("flake8")
    monkeypatch.setattr(hz, "EXEMPT", {})
    (tmp_path / "setup.cfg").write_text("[flake8]\nignore = E731\n", encoding="utf-8")
    (tmp_path / "a.py").write_text("f = lambda: 1  # noqa\n", encoding="utf-8")
    assert hz.main(["--root", str(tmp_path)]) == 1
    (tmp_path / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    assert hz.main(["--root", str(tmp_path)]) == 0
