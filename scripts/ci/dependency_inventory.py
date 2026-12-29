#!/usr/bin/env python3
"""Resolve what ABACUS installs, one clean environment per target.

The Safety step scans these inventories from its own environment, so scanner
dependencies can neither be mistaken for product dependencies nor change which
scanner version gets installed (#2853).

Usage: dependency_inventory.py --out DIR
Writes DIR/<target>.txt for each target. Any failed or empty target is an error.
"""

from __future__ import annotations

import argparse
import re
import subprocess  # nosec B404
import sys
import tempfile
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRODUCT = "abacus-dow"
# Separate targets, because the two requirement files need not be co-installable.
TARGETS = {
    "runtime": [".", "-r", "requirements.txt"],
    "test": ["-r", "requirements-test.txt"],
}
PINNED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*==[^\s=]+")


def _run(command: list[str]) -> str:
    # Fixed arguments from TARGETS; no shell.
    result = subprocess.run(  # nosec B603
        command, cwd=ROOT, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        tail = "\n".join((result.stderr or result.stdout).splitlines()[-5:])
        raise RuntimeError(f"{command[3:6]} exited {result.returncode}:\n{tail}")
    return result.stdout


def inventory(arguments: list[str], run=_run) -> list[str]:
    """Pinned third-party packages after installing ``arguments`` cleanly."""
    with tempfile.TemporaryDirectory() as folder:
        venv.create(folder, with_pip=True)
        scripts = "Scripts" if sys.platform == "win32" else "bin"
        python = str(Path(folder) / scripts / "python")
        pip = [python, "-m", "pip"]
        run([*pip, "install", "--quiet", *arguments])
        frozen = run([*pip, "freeze", "--all", "--exclude", PRODUCT])
    lines = [line.strip() for line in frozen.splitlines() if line.strip()]
    unpinned = [line for line in lines if not PINNED.fullmatch(line)]
    if unpinned:
        raise RuntimeError(f"cannot be matched to an advisory: {unpinned}")
    if not lines:
        raise RuntimeError("empty inventory")
    return sorted(lines, key=str.casefold)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Resolve ABACUS dependency inventories"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, arguments in TARGETS.items():
        try:
            lines = inventory(arguments)
        except RuntimeError as exc:
            print(f"::error title=Dependency inventory::{name}: {exc}")
            return 1
        (args.out / f"{name}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{name}: {len(lines)} packages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
