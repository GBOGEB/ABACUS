#!/usr/bin/env python3
"""Prepare an ABACUS release from a tag: identity, notes, manifest, checksums.

  base      print the version pyproject.toml declares
  identity  check the tag against pyproject.toml and governance/release_policy.yaml
  stamp     write the release-candidate version into pyproject.toml (rc tags only)
  notes     write release notes and the full change list from git history
  manifest  write release-manifest.json and SHA256SUMS for the built assets

Nothing here creates a tag or publishes a release.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "governance" / "release_policy.yaml"
TAG_RX = re.compile(r"v(\d+\.\d+\.\d+)(?:-rc\.([1-9]\d*))?")
MERGE_RX = re.compile(r"Merge pull request #(\d+) from [^/\s]+/(\S+)")
AUTOMATED_RX = re.compile(
    r"(automation|auto|dependabot)/|(deps|ci)\(deps\)|build\(deps"
)
SQUASH_RX = re.compile(r"^(.*) \(#(\d+)\)$")
NOTES_LIMIT = 60


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def load_policy(path: Path = POLICY) -> dict:
    policy = yaml.safe_load(path.read_text(encoding="utf-8"))["release_policy"]
    for key in ("current_target", "rollback_tag"):
        if not isinstance(policy.get(key), str) or not policy[key].strip():
            raise ValueError(f"release_policy.{key} is missing")
    return policy


def identity(tag: str, product_version: str, policy: dict) -> dict:
    """Release identity for ``tag``; ValueError when the tag is not admissible."""
    match = TAG_RX.fullmatch(tag)
    if not match:
        raise ValueError(f"{tag}: expected vX.Y.Z or vX.Y.Z-rc.N")
    base, rc = match.groups()
    if base != product_version:
        raise ValueError(f"{tag}: pyproject.toml declares {product_version}")
    if base != policy["current_target"]:
        raise ValueError(f"{tag}: release policy targets {policy['current_target']}")
    if policy["rollback_tag"] == tag:
        raise ValueError(f"{tag}: a release cannot be its own rollback target")
    return {
        "tag": tag,
        "package_version": f"{base}rc{rc}" if rc else base,
        "prerelease": rc is not None,
        "rollback_tag": policy["rollback_tag"],
    }


def product_version(path: Path) -> str:
    return tomllib.loads(path.read_text(encoding="utf-8"))["project"]["version"]


def stamp(path: Path, package_version: str) -> None:
    text = path.read_text(encoding="utf-8")
    current = product_version(path)
    line = f'version = "{current}"'
    if text.count(line) != 1:
        raise ValueError("pyproject.toml must contain its version line exactly once")
    path.write_text(
        text.replace(line, f'version = "{package_version}"'), encoding="utf-8"
    )


def parse_changes(log: str) -> list[tuple[int, str]]:
    """(PR number, title) from first-parent ``%s%x1f%b%x1e`` records, newest first."""
    changes = []
    for record in log.split("\x1e"):
        subject, _, body = record.strip().partition("\x1f")
        if merge := MERGE_RX.match(subject):
            title = next((ln.strip() for ln in body.splitlines() if ln.strip()), "")
            changes.append((int(merge.group(1)), title or merge.group(2)))
        elif squash := SQUASH_RX.match(subject):
            changes.append((int(squash.group(2)), squash.group(1)))
    return changes


def render_notes(info: dict, sha: str, commits: int, changes: list) -> str:
    authored = [item for item in changes if not AUTOMATED_RX.match(item[1])]
    lines = [
        f"# ABACUS {info['tag']}",
        "",
        f"Source commit: `{sha}`",
        f"Changes since {info['rollback_tag']}: {commits} commits, "
        f"{len(changes)} pull requests merged to `main` "
        f"({len(changes) - len(authored)} automated).",
        "",
        f"Rollback: {info['rollback_tag']}",
        "",
        "Install: `pip install` the `abacus_dow` wheel, then run `abacus self-smoke`.",
        "The `gbogeb_mcp_server` wheel is the separate MCP server for AI clients.",
        "A passing self-smoke shows that the package imports. It is not an analysis run",
        "or engineering acceptance.",
        "",
        "## Most recent changes (automated updates omitted)",
        "",
    ]
    lines += [f"- {title} (#{number})" for number, title in authored[:NOTES_LIMIT]]
    lines += ["", "Every merged pull request is listed in the attached CHANGES.md."]
    return "\n".join(lines) + "\n"


def render_changes(info: dict, changes: list) -> str:
    head = f"# Pull requests merged between {info['rollback_tag']} and {info['tag']}"
    body = [f"- #{number} {title}" for number, title in changes]
    return "\n".join([head, "", *body]) + "\n"


def write_manifest(assets: Path, info: dict, sha: str) -> dict:
    generated = {"release-manifest.json", "SHA256SUMS"}
    names = sorted(p.name for p in assets.iterdir() if p.is_file())
    files = {
        name: hashlib.sha256((assets / name).read_bytes()).hexdigest()
        for name in names
        if name not in generated
    }
    if not any(name.endswith(".whl") for name in files):
        raise ValueError("no wheel among the release assets")
    manifest = {
        "schema": "abacus.release_manifest.v1",
        **info,
        "source_sha": sha,
        "assets": files,
    }
    target = assets / "release-manifest.json"
    target.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    files["release-manifest.json"] = hashlib.sha256(target.read_bytes()).hexdigest()
    sums = "".join(f"{digest}  {name}\n" for name, digest in sorted(files.items()))
    (assets / "SHA256SUMS").write_text(sums, encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "step", choices=("base", "identity", "stamp", "notes", "manifest")
    )
    parser.add_argument("--tag", required=True)
    parser.add_argument("--version", help="base version, once pyproject is stamped")
    parser.add_argument("--assets", type=Path, default=ROOT / "release-artifacts")
    args = parser.parse_args(argv)

    project = ROOT / "pyproject.toml"
    info = identity(args.tag, args.version or product_version(project), load_policy())
    if args.step == "base":
        print(product_version(project))
        return 0
    if args.step == "identity":
        print(json.dumps(info, sort_keys=True))
        return 0
    if args.step == "stamp":
        stamp(project, info["package_version"])
        return 0
    sha = git("rev-parse", "HEAD")
    args.assets.mkdir(parents=True, exist_ok=True)
    if args.step == "notes":
        span = f"{info['rollback_tag']}..{sha}"
        log = git("log", "--first-parent", "--format=%s%x1f%b%x1e", span)
        changes = parse_changes(log)
        commits = int(git("rev-list", "--count", span))
        (args.assets / "RELEASE_NOTES.md").write_text(
            render_notes(info, sha, commits, changes), encoding="utf-8"
        )
        (args.assets / "CHANGES.md").write_text(
            render_changes(info, changes), encoding="utf-8"
        )
        return 0
    write_manifest(args.assets, info, sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
