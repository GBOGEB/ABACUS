#!/usr/bin/env python3
"""Decide the Bandit gate from the governed policy in .github/security/security.toml.

The scan stays repository-wide and the raw report is kept unchanged. This script only
decides which findings block, using the policy the repository already declares:

* ``[bandit.watch]`` rules block wherever they occur (tests included): they "must never be
  suppressed without review".
* Other findings block at or above ``severity`` AND ``confidence``.
* ``[bandit.skips]`` are honoured as written: B101 (assert) is waived in test files only, as
  its policy text says; any other listed skip is waived everywhere.
* Everything else is reported, counted and kept in the summary, but does not block.

Exit 0: no blocking findings. Exit 1: blocking findings. Exit 2: unreadable report or
policy (fail closed). Report validity (scan errors, zero files) stays with
``bandit_report_guard.py``, which runs first.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
import tomllib
from pathlib import Path

RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}
TEST_PATH = re.compile(
    r"(^|/)(tests?|testing)/|(^|/)test_[^/]*\.py$|_test\.py$|(^|/)conftest\.py$"
)
TEST_ONLY_SKIPS = {"B101"}


def load_policy(path: Path) -> dict:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    bandit = data.get("bandit")
    if not isinstance(bandit, dict):
        raise ValueError(f"{path}: missing [bandit] table")
    severity = str(bandit.get("severity", "")).upper()
    confidence = str(bandit.get("confidence", "")).upper()
    if severity not in RANK or confidence not in RANK:
        raise ValueError(
            f"{path}: [bandit] severity/confidence must be low, medium or high"
        )
    return {
        "severity": severity,
        "confidence": confidence,
        "skips": sorted(bandit.get("skips", {})),
        "watch": sorted(bandit.get("watch", {})),
    }


def is_test_path(filename: str) -> bool:
    return bool(TEST_PATH.search(filename.replace("\\", "/").lstrip("./")))


def classify(finding: dict, policy: dict) -> str:
    rule = finding.get("test_id", "")
    in_tests = is_test_path(finding.get("filename", ""))
    # Watch first: a rule promoted to watch blocks even if its skip entry remains.
    if rule in policy["watch"]:
        return "block_watch"
    if rule in TEST_ONLY_SKIPS and rule in policy["skips"] and in_tests:
        return "waived_test_only_skip"
    if rule in policy["skips"] and rule not in TEST_ONLY_SKIPS:
        return "waived_policy_skip"
    sev = RANK.get(str(finding.get("issue_severity", "")).upper(), 0)
    conf = RANK.get(str(finding.get("issue_confidence", "")).upper(), 0)
    if sev >= RANK[policy["severity"]] and conf >= RANK[policy["confidence"]]:
        return "block_threshold"
    return "report_below_threshold"


def evaluate(report: dict, policy: dict) -> dict:
    results = report.get("results")
    if not isinstance(results, list):
        raise ValueError("Bandit report is missing a results array")
    classes = collections.Counter()
    blocking = []
    for f in results:
        c = classify(f, policy)
        classes[c] += 1
        if c.startswith("block"):
            blocking.append(
                {
                    "rule": f.get("test_id"),
                    "class": c,
                    "severity": f.get("issue_severity"),
                    "confidence": f.get("issue_confidence"),
                    "path": f.get("filename", "").lstrip("./"),
                    "line": f.get("line_number"),
                    "in_tests": is_test_path(f.get("filename", "")),
                }
            )
    blocking.sort(
        key=lambda b: (
            b["in_tests"],
            -RANK.get(b["severity"], 0),
            b["rule"],
            b["path"],
            b["line"] or 0,
        )
    )
    return {
        "schema": "abacus.bandit_policy_gate.v1",
        "policy": policy,
        "raw_findings": len(results),
        "classes": dict(sorted(classes.items())),
        "blocking_total": len(blocking),
        "blocking_in_code": sum(not b["in_tests"] for b in blocking),
        "blocking_by_rule": dict(
            collections.Counter(b["rule"] for b in blocking).most_common()
        ),
        "blocking": blocking,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("report", type=Path)
    ap.add_argument(
        "--policy", type=Path, default=Path(".github/security/security.toml")
    )
    ap.add_argument(
        "--out", type=Path, default=None, help="write the decision JSON here"
    )
    args = ap.parse_args(argv)
    try:
        policy = load_policy(args.policy)
        decision = evaluate(json.loads(args.report.read_text(encoding="utf-8")), policy)
    except (
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        tomllib.TOMLDecodeError,
        ValueError,
    ) as exc:
        print(f"BANDIT_POLICY_GATE_INVALID: {exc}", file=sys.stderr)
        return 2
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(decision, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    print(
        "BANDIT_POLICY_GATE "
        f"raw={decision['raw_findings']} blocking={decision['blocking_total']} "
        f"blocking_in_code={decision['blocking_in_code']} classes={json.dumps(decision['classes'], sort_keys=True)}"
    )
    for b in decision["blocking"][:50]:
        print(
            f"  BLOCK {b['rule']} {b['severity']}/{b['confidence']} {b['path']}:{b['line']}"
        )
    if decision["blocking_total"] > 50:
        print(f"  ... {decision['blocking_total'] - 50} more in the decision JSON")
    return 1 if decision["blocking_total"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
