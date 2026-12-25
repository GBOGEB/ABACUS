"""The abacus-dow wheel must contain the engine, and self-smoke must run from it."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from setuptools import find_packages

from DMAIC_V3 import self_smoke

ROOT = Path(__file__).resolve().parents[1]


def _discovered() -> set[str]:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    find = config["tool"]["setuptools"]["packages"]["find"]
    found: set[str] = set()
    for where in find["where"]:
        found.update(
            find_packages(
                str(ROOT / where), include=find["include"], exclude=find["exclude"]
            )
        )
    return found


@pytest.mark.parametrize(
    "package",
    ["DMAIC_V3", "DMAIC_V3.core", "DMAIC_V3.phases", "DMAIC_V3.agents", "dmaic"],
)
def test_runtime_package_is_shipped(package):
    assert package in _discovered()


def test_every_engine_package_is_shipped_and_tests_are_not():
    on_disk = {
        ".".join(init.parent.relative_to(ROOT).parts)
        for init in (ROOT / "DMAIC_V3").rglob("__init__.py")
    }
    engine = {name for name in on_disk if not name.startswith("DMAIC_V3.tests")}
    shipped = {name for name in _discovered() if name.startswith("DMAIC_V3")}
    assert shipped == engine


def test_installed_receipt_lists_repository_probes_as_not_run(monkeypatch):
    def no_git(*_args):
        raise AssertionError("an installed wheel must not call git")

    monkeypatch.setattr(self_smoke, "_is_source_checkout", lambda: False)
    monkeypatch.setattr(self_smoke, "_git", no_git)
    receipt = self_smoke.run_self_smoke()
    assert receipt["execution"] == "installed-package"
    assert receipt["not_run"] == ["ssot_authority", "schema_surfaces"]
    assert receipt["total"] == 5
    assert receipt["commit_sha"] is None
    assert not {"ssot_authority", "schema_surfaces"} & {
        stage["name"] for stage in receipt["stages"]
    }


def test_source_receipt_is_unchanged():
    receipt = self_smoke.run_self_smoke()
    assert receipt["total"] == 7
    assert "execution" not in receipt and "not_run" not in receipt
