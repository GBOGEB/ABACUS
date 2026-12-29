"""Keep the Flake8 families that hide real defects at zero across the whole repository.

``scripts/ci_pr_debt_ratchet.py`` stops a pull request from adding debt to the files it
touches. This check is absolute: any finding below fails, wherever it is, unless the exact
file, code and count is listed in ``EXEMPT``. An exemption that is no longer needed fails too,
so the list can only shrink.
"""

from __future__ import annotations

import argparse
import contextlib
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

CODES = ("E999", "F821", "F601", "F811", "E731", "E722", "E741", "F841")
FINDING = re.compile(r"^(?P<path>.+?):\d+:\d+: (?P<code>[A-Z]+\d+) ")

# (path, code) -> count. These files are bound by content hash to recorded evidence, so a
# style edit would break the binding. Fix the finding when the file is next re-bound.
EXEMPT = {
    ("DMAIC_V3/phases/phase4_improve.py", "F811"): 2,  # g3a_w16_epoch.json
    ("tests/test_wave_claims_portable.py", "E731"): 1,  # MIP/kit/KIT_MANIFEST.json
    ("tools/w70_wave_pulse_metrics.py", "E731"): 1,  # G3CS_CONVERGENCE_INPUT.json
}


def run_flake8(root: Path, report: Path) -> int:
    """Run Flake8 in this process from ``root``; findings go to ``report``. Return its exit code."""
    try:
        from flake8.main.cli import main as flake8_main
    except ImportError as exc:
        raise RuntimeError(f"flake8 is not installed: {exc}") from exc
    # No repository config, so an ignore list cannot hide a finding.
    options = ["--isolated", "--disable-noqa", "--select=" + ",".join(CODES)]
    with contextlib.chdir(root):
        return int(flake8_main([*options, f"--output-file={report}", "."]))


def scan(root: Path) -> list[str]:
    """Return the finding lines, or raise if the run cannot be trusted."""
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "findings.txt"
        code = run_flake8(root, report)
        text = report.read_text(encoding="utf-8") if report.exists() else ""
    if code not in (0, 1):
        raise RuntimeError(f"flake8 did not run cleanly: exit code {code}")
    lines = [line for line in text.splitlines() if line.strip()]
    if (code == 1) != bool(lines):
        raise RuntimeError("flake8 exit code and output disagree")
    return lines


def evaluate(lines: list[str], exempt: dict[tuple[str, str], int]) -> list[str]:
    """Return the problems: findings beyond the exemptions, and exemptions no longer used."""
    seen: Counter[tuple[str, str]] = Counter()
    where: dict[tuple[str, str], list[str]] = {}
    for line in lines:
        match = FINDING.match(line)
        if not match:
            raise RuntimeError(f"unreadable flake8 line: {line}")
        key = (match["path"].replace("\\", "/").removeprefix("./"), match["code"])
        seen[key] += 1
        where.setdefault(key, []).append(line)
    problems = []
    for key, count in sorted(seen.items()):
        if count > exempt.get(key, 0):
            problems.extend(where[key])
    for (path, code), allowed in sorted(exempt.items()):
        if seen[(path, code)] < allowed:
            problems.append(f"{path}: {code} exemption is stale; remove it from EXEMPT")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    try:
        problems = evaluate(scan(args.root), EXEMPT)
    except RuntimeError as exc:
        print(f"HARD_ZERO=ERROR {exc}", file=sys.stderr)
        return 2
    for problem in problems:
        print(problem)
    print(f"HARD_ZERO={'FAIL' if problems else 'PASS'} problems={len(problems)}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
