"""Publish the DMAIC commit metrics as GitHub Actions step outputs.

Writes exactly three outputs to the file named by ``GITHUB_OUTPUT``: ``quality_score``,
``phase_health`` and ``escalate``. Everything is validated first, so a malformed metrics file
or a missing output path fails the step instead of leaving the outputs silently empty.

The score is a proxy built from file counts and commit activity. It is not measured test
coverage or engineering quality, and it grants no admission.
"""

from __future__ import annotations

import json
import math
import os
import sys
from collections.abc import Mapping
from pathlib import Path


def step_outputs(metrics: object) -> dict[str, str]:
    """Return the three validated outputs, each on a single line."""
    if not isinstance(metrics, dict):
        raise ValueError("metrics must be a JSON object")
    score = metrics.get("quality_score")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise ValueError("quality_score must be a number")
    if not math.isfinite(score) or not 0 <= score <= 100:
        raise ValueError("quality_score must be finite and between 0 and 100")
    phases = metrics.get("phase_scores")
    if not isinstance(phases, dict) or not phases:
        raise ValueError("phase_scores must be a non-empty object")
    escalate = metrics.get("escalate")
    if not isinstance(escalate, bool):
        raise ValueError("escalate must be true or false")
    return {
        "quality_score": str(score),
        "phase_health": json.dumps(phases, allow_nan=False, separators=(",", ":")),
        "escalate": "true" if escalate else "false",
    }


def main(argv: list[str], environ: Mapping[str, str]) -> int:
    if len(argv) != 1:
        print("usage: dmaic_metrics_outputs.py METRICS_JSON", file=sys.stderr)
        return 2
    target = environ.get("GITHUB_OUTPUT", "")
    if not target:
        print("::error::GITHUB_OUTPUT is not set; no job output was published")
        return 1
    try:
        outputs = step_outputs(json.loads(Path(argv[0]).read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(f"::error::DMAIC metrics are not publishable: {exc}")
        return 1
    with open(target, "a", encoding="utf-8", newline="\n") as handle:
        handle.writelines(f"{name}={value}\n" for name, value in outputs.items())
    if outputs["escalate"] == "true":
        print(
            "::warning::DMAIC activity proxy asks for escalation "
            f"(score {outputs['quality_score']}/100). Advisory unless "
            "DMAIC_ESCALATION_ENABLED is 'true'."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], os.environ))
