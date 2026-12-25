"""release/build_release.py: tag admission, stamping, notes and manifest."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "abacus_build_release", ROOT / "release" / "build_release.py"
)
br = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(br)

POLICY = {"current_target": "5.0.0", "rollback_tag": "v4.4.0"}


def test_candidate_and_stable_identity():
    rc = br.identity("v5.0.0-rc.1", "5.0.0", POLICY)
    assert rc["package_version"] == "5.0.0rc1" and rc["prerelease"] is True
    stable = br.identity("v5.0.0", "5.0.0", POLICY)
    assert stable["package_version"] == "5.0.0" and stable["prerelease"] is False


@pytest.mark.parametrize(
    "tag",
    ["v2026.12.22-1611", "5.0.0", "v5.0.0-rc.0", "v5.0.0-beta", "v5.0.1", "v5.0.0\n"],
)
def test_other_tags_are_refused(tag):
    with pytest.raises(ValueError):
        br.identity(tag, "5.0.0", POLICY)


def test_policy_target_and_rollback_are_enforced():
    with pytest.raises(ValueError, match="policy targets"):
        br.identity("v5.0.0", "5.0.0", {**POLICY, "current_target": "5.1.0"})
    with pytest.raises(ValueError, match="own rollback"):
        br.identity("v5.0.0", "5.0.0", {**POLICY, "rollback_tag": "v5.0.0"})


def test_repository_policy_admits_the_declared_version():
    version = br.product_version(ROOT / "pyproject.toml")
    assert br.identity(f"v{version}-rc.1", version, br.load_policy())["prerelease"]


def test_incomplete_policy_is_refused(tmp_path):
    path = tmp_path / "policy.yaml"
    path.write_text("release_policy:\n  current_target: '5.0.0'\n", encoding="utf-8")
    with pytest.raises(ValueError, match="rollback_tag"):
        br.load_policy(path)


def test_stamp_changes_only_the_version(tmp_path):
    path = tmp_path / "pyproject.toml"
    path.write_text('[project]\nname = "x"\nversion = "5.0.0"\n', encoding="utf-8")
    br.stamp(path, "5.0.0rc1")
    assert path.read_text(encoding="utf-8") == (
        '[project]\nname = "x"\nversion = "5.0.0rc1"\n'
    )


def test_changes_come_from_merges_and_squashes():
    log = (
        "Merge pull request #7 from a/b\x1f\nfix: real title\n\x1e\n"
        "feat: squashed (#6)\x1f\x1e\n"
        "Merge pull request #5 from a/fix/no-title\x1f\x1e\n"
        "direct commit\x1f\x1e"
    )
    assert br.parse_changes(log) == [
        (7, "fix: real title"),
        (6, "feat: squashed"),
        (5, "fix/no-title"),
    ]


def test_notes_carry_rollback_line_and_point_to_the_full_list():
    info = br.identity("v5.0.0-rc.1", "5.0.0", POLICY)
    changes = [(n, f"change {n}") for n in range(br.NOTES_LIMIT + 5)]
    changes.insert(0, (900, "dependabot/pip/x"))
    notes = br.render_notes(info, "a" * 40, 99, changes)
    assert "\nRollback: v4.4.0\n" in notes
    assert "99 commits" in notes and "(1 automated)" in notes
    assert "dependabot" not in notes and "attached CHANGES.md" in notes
    assert notes.count("\n- ") == br.NOTES_LIMIT


def test_manifest_hashes_every_asset_and_needs_a_wheel(tmp_path):
    info = br.identity("v5.0.0", "5.0.0", POLICY)
    (tmp_path / "RELEASE_NOTES.md").write_text("n", encoding="utf-8")
    with pytest.raises(ValueError, match="no wheel"):
        br.write_manifest(tmp_path, info, "b" * 40)
    (tmp_path / "x.whl").write_bytes(b"wheel")
    br.write_manifest(tmp_path, info, "b" * 40)
    manifest = json.loads((tmp_path / "release-manifest.json").read_text("utf-8"))
    assert manifest["assets"]["x.whl"] == hashlib.sha256(b"wheel").hexdigest()
    assert manifest["source_sha"] == "b" * 40
    sums = (tmp_path / "SHA256SUMS").read_text("utf-8")
    assert {ln.split("  ")[1] for ln in sums.splitlines()} == {
        "RELEASE_NOTES.md",
        "x.whl",
        "release-manifest.json",
    }


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A minimal checkout: pyproject.toml plus a git double with two merges."""
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "5.0.0"\n', encoding="utf-8"
    )
    answers = {
        "rev-parse": "c" * 40,
        "rev-list": "12",
        "log": "Merge pull request #2 from o/fix/two\x1f\x1efeat: one (#1)\x1f\x1e",
    }
    monkeypatch.setattr(br, "ROOT", tmp_path)
    monkeypatch.setattr(br, "load_policy", lambda: POLICY)
    monkeypatch.setattr(br, "git", lambda *args: answers[args[0]])
    return tmp_path


def test_command_line_runs_a_release_end_to_end(checkout, capsys):
    tag = ["--tag", "v5.0.0-rc.1"]
    assert br.main(["base", *tag]) == 0
    assert capsys.readouterr().out == "5.0.0\n"
    assert br.main(["identity", *tag]) == 0
    assert json.loads(capsys.readouterr().out)["package_version"] == "5.0.0rc1"
    assert br.main(["stamp", *tag]) == 0
    assert br.product_version(checkout / "pyproject.toml") == "5.0.0rc1"

    assets = checkout / "assets"
    rest = [*tag, "--version", "5.0.0", "--assets", str(assets)]
    assert br.main(["notes", *rest]) == 0
    assert "12 commits, 2 pull requests" in (assets / "RELEASE_NOTES.md").read_text(
        "utf-8"
    )
    assert "- #2 fix/two" in (assets / "CHANGES.md").read_text("utf-8")
    (assets / "x.whl").write_bytes(b"wheel")
    assert br.main(["manifest", *rest]) == 0
    manifest = json.loads((assets / "release-manifest.json").read_text("utf-8"))
    assert manifest["source_sha"] == "c" * 40
    assert set(manifest["assets"]) == {"CHANGES.md", "RELEASE_NOTES.md", "x.whl"}


def test_stamp_refuses_an_ambiguous_version_line(tmp_path):
    path = tmp_path / "pyproject.toml"
    path.write_text(
        '[project]\nversion = "5.0.0"\n[tool.x]\nversion = "5.0.0"\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="exactly once"):
        br.stamp(path, "5.0.0rc1")


def test_git_runs_in_the_repository(monkeypatch):
    seen = {}

    def fake(command, cwd, text):
        seen.update(command=command, cwd=cwd)
        return " abc\n"

    monkeypatch.setattr(br.subprocess, "check_output", fake)
    assert br.git("rev-parse", "HEAD") == "abc"
    assert seen == {"command": ["git", "rev-parse", "HEAD"], "cwd": br.ROOT}
