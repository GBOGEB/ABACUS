"""The abacus-dow wheel must contain the engine, and self-smoke must run from it."""

from __future__ import annotations

import tomllib
from fnmatch import fnmatchcase
from pathlib import Path

import pytest

from DMAIC_V3 import self_smoke

ROOT = Path(__file__).resolve().parents[1]


def _discovered() -> set[str]:
    """Packages setuptools finds, computed here because CI may lack setuptools."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    find = config["tool"]["setuptools"]["packages"]["find"]
    assert find["namespaces"] is False

    def wanted(name: str) -> bool:
        return any(fnmatchcase(name, rule) for rule in find["include"]) and not any(
            fnmatchcase(name, rule) for rule in find["exclude"]
        )

    found: set[str] = set()
    for base in (ROOT / "DMAIC_V3", ROOT / "local_mcp", ROOT / "src" / "dmaic"):
        where = base.parent
        assert where.relative_to(ROOT).as_posix() in find["where"]
        for init in base.rglob("__init__.py"):
            parts = init.parent.relative_to(where).parts
            chain = [where.joinpath(*parts[: n + 1]) for n in range(len(parts))]
            if all((folder / "__init__.py").is_file() for folder in chain):
                found.add(".".join(parts))
    return {name for name in found if wanted(name)}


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
    assert receipt["total"] == 6
    assert receipt["commit_sha"] is None
    assert not {"ssot_authority", "schema_surfaces"} & {
        stage["name"] for stage in receipt["stages"]
    }


def test_source_receipt_is_unchanged():
    receipt = self_smoke.run_self_smoke()
    assert receipt["total"] == 8
    assert "execution" not in receipt and "not_run" not in receipt


def test_mcp_agent_packages_are_shipped():
    assert {
        "local_mcp",
        "local_mcp.agents",
        "DMAIC_V3.local_mcp",
        "DMAIC_V3.local_mcp.agents",
    } <= _discovered()


def test_smoke_loads_every_mcp_agent_file():
    expected = {
        "local_mcp": ROOT / "local_mcp" / "agents",
        "DMAIC_V3.local_mcp": ROOT / "DMAIC_V3" / "local_mcp" / "agents",
    }
    detail = self_smoke._probe_mcp_agents()
    assert detail["orchestrator_agents"] == 4
    assert detail["agent_files"] == {
        owner: len([p for p in folder.glob("*.py") if p.stem != "__init__"])
        for owner, folder in expected.items()
    }
