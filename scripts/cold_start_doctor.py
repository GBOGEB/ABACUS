#!/usr/bin/env python3
"""
# Version: 1.0.0
# Date: 2025-11-25
# Description: Auto-generated version header
"""

import io
import json
import runpy
import shutil
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def probe_engine_version():
    """Exercise the fixed module entry point in this diagnostic process."""
    module = "DMAIC_V3.dmaic_v3_engine"
    argv = [module, "--version"]
    previous_argv = sys.argv
    stdout, stderr = io.StringIO(), io.StringIO()
    rc = 127
    try:
        sys.argv = argv
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                runpy.run_module(module, run_name="__main__", alter_sys=True)
            except SystemExit as exc:
                if exc.code is None:
                    rc = 0
                elif isinstance(exc.code, int):
                    rc = exc.code
                else:
                    rc = 1
                    print(exc.code, file=sys.stderr)
            # The governed engine explicitly exits; a missing exit is not proof.
    except Exception as exc:
        print(str(exc), file=stderr)
    finally:
        sys.argv = previous_argv
    return {
        "cmd": [sys.executable, "-m", module, "--version"],
        "execution": "in_process_module",
        "rc": rc,
        "stdout": stdout.getvalue().strip(),
        "stderr": stderr.getvalue().strip(),
    }


def main():
    report = {
        "cwd": str(Path.cwd()),
        "root": str(ROOT),
        "python": sys.version,
        "python_exe": sys.executable,
        "sys_path_head": sys.path[:5],
        "checks": {},
        "tools": {},
        "actions": [],
    }

    # Check repo structure
    report["checks"]["root_exists"] = Path(report["root"]).exists()
    report["checks"]["dmaic_dir_exists"] = (ROOT / "DMAIC_V3").exists()
    report["checks"]["dmaic_init_exists"] = (ROOT / "DMAIC_V3" / "__init__.py").exists()

    # Try importing DMAIC_V3
    try:
        sys.path.insert(0, str(ROOT))
        import DMAIC_V3  # noqa

        report["checks"]["import_DMAIC_V3"] = True
    except Exception:
        report["checks"]["import_DMAIC_V3"] = False
        report["actions"].append("Create package marker: DMAIC_V3/__init__.py")
        report["actions"].append("Run from repo root: cd {}".format(report["root"]))
        report["actions"].append(
            "Add repo root to PYTHONPATH if running from elsewhere."
        )

    # External tools presence
    for tool in ["pandoc", "xelatex", "gh"]:
        report["tools"][tool] = shutil.which(tool) or ""

    # Engine version
    ev = probe_engine_version()
    report["engine_version"] = ev

    # Knowledge and reports existence
    report["checks"]["knowledge_dir"] = (ROOT / "knowledge_packages").exists()
    report["checks"]["reports_dir"] = (ROOT / "DMAIC_V3_OUTPUT" / "reports").exists()

    print(json.dumps(report, indent=2))
    # Fail if import is broken or engine version invocation fails
    ok = report["checks"]["import_DMAIC_V3"] and ev["rc"] == 0
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
