"""Synthetic receipt canaries, not live advisory qualification."""

import importlib.util
import json
from pathlib import Path
import unittest

PATH = Path(__file__).resolve().parents[1] / "scripts/ci/safety_report_guard.py"
SPEC = importlib.util.spec_from_file_location("safety_report_guard", PATH)
GUARD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GUARD)


def receipt(found=0, ignored=0):
    return {
        "report_meta": {
            "packages_found": 1,
            "vulnerabilities_found": found,
            "vulnerabilities_ignored": ignored,
        },
        "scanned_packages": {"demo": {"name": "demo", "version": "1.0"}},
        "vulnerabilities": [
            {"vulnerability_id": str(i)} for i in range(found)
        ],
        "ignored_vulnerabilities": [
            {"vulnerability_id": str(i)} for i in range(ignored)
        ],
    }


class SafetyReceiptTests(unittest.TestCase):
    def assert_status(self, data, scanner_exit, status):
        self.assertEqual(GUARD.evaluate(data, scanner_exit)[0], status)

    def test_clean(self):
        self.assert_status(json.dumps(receipt()), 0, 0)

    def test_findings_even_if_scanner_exit_zero(self):
        self.assert_status(json.dumps(receipt(found=1)), 0, 1)

    def test_ignored_not_clean(self):
        self.assert_status(json.dumps(receipt(ignored=1)), 0, 1)

    def test_scanner_crash(self):
        self.assert_status(json.dumps(receipt()), 2, 2)

    def test_empty_success_is_unknown(self):
        self.assert_status("", 0, 2)

    def test_inconsistent_counts(self):
        data = receipt()
        data["report_meta"]["vulnerabilities_found"] = 1
        self.assert_status(json.dumps(data), 0, 2)

    def test_empty_inventory(self):
        data = receipt()
        data["report_meta"]["packages_found"] = 0
        data["scanned_packages"] = {}
        self.assert_status(json.dumps(data), 0, 2)

    def test_boolean_count(self):
        data = receipt()
        data["report_meta"]["packages_found"] = True
        self.assert_status(json.dumps(data), 0, 2)

    def test_reject_arbitrary_prefix_suffix_and_duplicate_json(self):
        valid = json.dumps(receipt())
        for data in ("error\n" + valid, valid + "\nerror", valid + valid):
            with self.subTest(data=data):
                self.assert_status(data, 0, 2)

    def test_nonfinite_json(self):
        data = receipt()
        data["unexpected"] = float("nan")
        self.assert_status(json.dumps(data), 0, 2)

    def test_duplicate_key(self):
        valid = json.dumps(receipt())
        data = valid.replace(
            '"packages_found": 1', '"packages_found": 0, "packages_found": 1'
        )
        self.assert_status(data, 0, 2)

    def test_inventory_match_normalizes_package_name(self):
        data = receipt()
        data["scanned_packages"]["demo"]["name"] = "Example_pkg"
        expected = GUARD.parse_inventory("example-pkg==1.0\n")
        self.assertEqual(GUARD.evaluate(json.dumps(data), 0, expected)[0], 0)

    def test_wrong_version_partial_extra_and_duplicate_inventory(self):
        data = receipt()
        raw = json.dumps(data)
        for expected in (
            {"demo": "2.0"}, {"demo": "1.0", "extra": "2.0"}, {"other": "1.0"}
        ):
            with self.subTest(expected=expected):
                self.assertEqual(GUARD.evaluate(raw, 0, expected)[0], 2)
        data["scanned_packages"]["other"] = {"name": "DEMO", "version": "1.0"}
        data["report_meta"]["packages_found"] = 2
        self.assertEqual(GUARD.evaluate(json.dumps(data), 0, {"demo": "1.0"})[0], 2)

    def test_inventory_invalid_duplicate_empty_and_unpinned(self):
        for raw in ("", "demo", "demo==1\nDEMO==2", "demo @ file:///tmp/x"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    GUARD.parse_inventory(raw)

    def test_observed_deprecation_wrapper(self):
        notice = (
            "+=====+\n\n"
            "DEPRECATED: this command (`check`) has been DEPRECATED, "
            "and will be unsupported beyond 01 June 2024.\n\n"
            "We highly encourage switching to the new `scan` command "
            "which is easier to use, more powerful, and can be set up to "
            "mimic the deprecated command if required.\n\n+=====+"
        )
        self.assert_status(
            notice + "\n" + json.dumps(receipt()) + "\n" + notice, 0, 0
        )


if __name__ == "__main__":
    unittest.main()
