"""Fail closed on an invalid legacy Safety check JSON receipt.

This validates receipt consistency, not scanner or inventory authority.
No report contents (including package names or account metadata) are logged.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

# Safety 3.8.1 emits this specific notice before and after the JSON report.
_NOTICE = re.compile(
    r"\s*\+={3,}\+\s*"
    r"DEPRECATED: this command \(`check`\) has been DEPRECATED, "
    r"and will be unsupported beyond 01 June 2024\.\s*"
    r"We highly encourage switching to the new `scan` command "
    r"which is easier to use, more powerful, and can be set up to "
    r"mimic the deprecated command if required\.\s*\+={3,}\+\s*"
)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("nonfinite JSON value")


def _count(meta, name):
    value = meta.get(name)
    if type(value) is not int or value < 0:
        raise ValueError("missing or invalid count")
    return value


def _name(value):
    return re.sub(r"[-_.]+", "-", value).lower()


def parse_inventory(raw):
    """Parse pip freeze's pinned target inventory, refusing duplicate names."""
    result = {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s=]+)", line.strip())
        if not match:
            raise ValueError("invalid inventory row")
        name, version = match.groups()
        key = _name(name)
        if key in result:
            raise ValueError("duplicate inventory name")
        result[key] = version
    if not result:
        raise ValueError("empty target inventory")
    return result


def evaluate(raw, scanner_exit, expected=None):
    """Return (status, safe summary): 0 clean, 1 findings, 2 unknown/error."""
    try:
        # Only strip the observed notice at the boundaries, never scan ahead
        # through arbitrary bytes for a conveniently shaped nested object.
        stripped = raw.strip()
        prefix = _NOTICE.match(stripped)
        if prefix:
            stripped = stripped[prefix.end() :].lstrip()
        decoder = json.JSONDecoder(
            object_pairs_hook=_unique_pairs, parse_constant=_reject_constant
        )
        payload, end = decoder.raw_decode(stripped)
        suffix = stripped[end:].strip()
        if suffix and not _NOTICE.fullmatch(suffix):
            raise ValueError("unexpected data after report")
        if not isinstance(payload, dict):
            raise ValueError("report not object")
        meta = payload.get("report_meta")
        if not isinstance(meta, dict):
            raise ValueError("missing metadata")
        packages = payload.get("scanned_packages")
        vulnerabilities = payload.get("vulnerabilities")
        ignored_entries = payload.get("ignored_vulnerabilities")
        found = _count(meta, "vulnerabilities_found")
        ignored = _count(meta, "vulnerabilities_ignored")
        count = _count(meta, "packages_found")
        if (
            not isinstance(packages, dict)
            or not count
            or len(packages) != count
            or not all(
                isinstance(entry, dict)
                and isinstance(entry.get("name"), str)
                and bool(entry["name"])
                and isinstance(entry.get("version"), str)
                and bool(entry["version"])
                for entry in packages.values()
            )
            or not isinstance(vulnerabilities, list)
            or len(vulnerabilities) != found
            or not isinstance(ignored_entries, list)
            or len(ignored_entries) != ignored
        ):
            raise ValueError("inconsistent receipt")
        if expected is not None:
            actual = {}
            for entry in packages.values():
                key = _name(entry["name"])
                if key in actual:
                    raise ValueError("duplicate scanned package name")
                actual[key] = entry["version"]
            if actual != expected:
                raise ValueError("target inventory mismatch")
        if not all(
            isinstance(entry, dict) and entry.get("vulnerability_id")
            for entry in vulnerabilities + ignored_entries
        ):
            raise ValueError("invalid vulnerability entry")
    except (ValueError, TypeError, RecursionError):
        return 2, "Safety receipt UNKNOWN: invalid or incomplete report."

    summary = (
        f"Safety receipt: packages={count}; findings={found}; "
        f"ignored={ignored}; scanner_exit={scanner_exit}."
    )
    if found or ignored:
        return 1, summary
    if scanner_exit != 0:
        return 2, summary + " Scanner did not succeed."
    return 0, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--scanner-exit", type=int, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    args = parser.parse_args()
    try:
        raw = args.report.read_text(encoding="utf-8")
        inventory_bytes = args.inventory.read_bytes()
        expected = parse_inventory(inventory_bytes.decode("utf-8"))
    except (OSError, UnicodeError, ValueError):
        print("Safety receipt UNKNOWN: report or target inventory unavailable/invalid.")
        return 2
    print(
        f"Target inventory: packages={len(expected)}; sha256="
        f"{hashlib.sha256(inventory_bytes).hexdigest()}."
    )
    status, summary = evaluate(raw, args.scanner_exit, expected)
    print(summary)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
