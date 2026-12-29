#!/usr/bin/env python3
"""Collect the per-commit DMAIC metrics and publish them as GitHub Actions outputs.

The quality score is a proxy built from file counts and commit activity. It does
not measure test results or coverage, so it gives no quality or release credit.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import subprocess
from pathlib import Path
from typing import Any, Mapping

SCORE_BASIS = "file-count and commit-activity proxy; not measured quality or coverage"
ESCALATION_THRESHOLD = 70
PHASES = {
    "define": "DMAIC_V3/core",
    "measure": "DMAIC_V3/tests",
    "analyze": "DMAIC_V3",
    "improve": "local_mcp",
    "control": "docs",
}
PHASE_WEIGHT = 20
OUTPUT_NAMES = ("quality_score", "phase_health", "escalate")


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=True
    ).stdout


def _lines(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return 0


def collect(root: Path, env: Mapping[str, str]) -> dict[str, Any]:
    """Read the checkout and return the metrics document."""
    recent = [
        line
        for line in _git(root, "log", "--oneline", "--since=30 days ago").splitlines()
        if line.strip()
    ]
    total = int(_git(root, "rev-list", "--count", "HEAD").strip())
    py_files = list(root.rglob("*.py"))
    test_files = [f for f in py_files if "test" in f.name.lower()]
    phases = {}
    for phase, folder in PHASES.items():
        count = len(list(root.glob(f"{folder}/**/*.py")))
        phases[phase] = {
            "files": count,
            "score": min(100, count * 5),
            "weight": PHASE_WEIGHT,
        }
    raw = sum(p["score"] * p["weight"] / 100 for p in phases.values())
    score = round(min(100, raw + min(10, len(recent) * 0.5)), 1)
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    return {
        "timestamp": now.isoformat() + "Z",
        "trigger": env.get("GITHUB_EVENT_NAME", ""),
        "ref": env.get("GITHUB_REF_NAME", ""),
        "sha": env.get("GITHUB_SHA", "")[:12],
        "quality_score": score,
        "score_basis": SCORE_BASIS,
        "total_commits": total,
        "recent_commits": len(recent),
        "python_files": len(py_files),
        "test_files": len(test_files),
        "total_loc": sum(_lines(f) for f in py_files),
        "html_docs": len(list((root / "docs").rglob("*.html"))),
        "markdown_docs": len(list(root.rglob("*.md"))),
        "workflows": len(list((root / ".github" / "workflows").glob("*.yml"))),
        "phase_scores": phases,
        "escalate": score < ESCALATION_THRESHOLD or not test_files,
    }


def output_lines(metrics: Mapping[str, Any]) -> list[str]:
    """Return the three output lines, or raise ValueError on unusable metrics."""
    score = metrics.get("quality_score")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise ValueError("quality_score is not a number")
    if not math.isfinite(score) or not 0 <= score <= 100:
        raise ValueError(f"quality_score {score} is outside 0..100")
    if not isinstance(metrics.get("escalate"), bool):
        raise ValueError("escalate is not a boolean")
    if not isinstance(metrics.get("phase_scores"), dict):
        raise ValueError("phase_scores is not a mapping")
    values = (
        str(score),
        json.dumps(metrics["phase_scores"], allow_nan=False),
        "true" if metrics["escalate"] else "false",
    )
    return [f"{name}={value}" for name, value in zip(OUTPUT_NAMES, values)]


def publish_outputs(metrics: Mapping[str, Any], env: Mapping[str, str]) -> None:
    """Append the outputs to the file that GitHub Actions names in GITHUB_OUTPUT."""
    target = env.get("GITHUB_OUTPUT")
    if not target:
        raise ValueError("GITHUB_OUTPUT is not set")
    lines = output_lines(metrics)
    with open(target, "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main() -> int:
    root = Path.cwd()
    metrics = collect(root, os.environ)
    publish_outputs(metrics, os.environ)
    out = root / "docs" / "api" / "dmaic_metrics.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(metrics, indent=2)
    out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
