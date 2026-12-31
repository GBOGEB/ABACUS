"""Synthetic receipt canaries, not live advisory qualification."""

import contextlib
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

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
        "vulnerabilities": [{"vulnerability_id": str(i)} for i in range(found)],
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
            {"demo": "2.0"},
            {"demo": "1.0", "extra": "2.0"},
            {"other": "1.0"},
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
        self.assert_status(notice + "\n" + json.dumps(receipt()) + "\n" + notice, 0, 0)

    def test_malformed_report_shapes_are_unknown(self):
        no_meta = receipt()
        del no_meta["report_meta"]
        no_id = receipt(found=1)
        no_id["vulnerabilities"] = [{"advisory": "x"}]
        for data in ([], no_meta, no_id):
            with self.subTest(data=data):
                self.assert_status(json.dumps(data), 0, 2)

    def test_blank_inventory_lines_are_skipped(self):
        self.assertEqual(GUARD.parse_inventory("\ndemo==1.0\n\n"), {"demo": "1.0"})


class CommandLineTests(unittest.TestCase):
    """The workflow gates on this exit code, so run the real entrypoint."""

    INVENTORY = "demo==1.0\n"

    def run_main(self, report, scanner_exit="0", inventory=INVENTORY):
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.json"
            inventory_path = Path(tmp) / "inventory.txt"
            if report is not None:
                report_path.write_text(report, encoding="utf-8", newline="\n")
            if inventory is not None:
                inventory_path.write_text(inventory, encoding="utf-8", newline="\n")
            argv = [
                "safety_report_guard.py",
                str(report_path),
                "--scanner-exit",
                scanner_exit,
                "--inventory",
                str(inventory_path),
            ]
            out = io.StringIO()
            with unittest.mock.patch("sys.argv", argv), contextlib.redirect_stdout(out):
                status = GUARD.main()
        return status, out.getvalue()

    def test_clean_receipt_exits_zero_and_records_the_inventory_hash(self):
        status, out = self.run_main(json.dumps(receipt()))
        self.assertEqual(status, 0)
        self.assertIn(hashlib.sha256(self.INVENTORY.encode()).hexdigest(), out)

    def test_findings_exit_one_without_naming_packages(self):
        status, out = self.run_main(json.dumps(receipt(found=1)), "64")
        self.assertEqual(status, 1)
        self.assertNotIn("demo", out)

    def test_scanner_failure_and_inventory_mismatch_exit_two(self):
        clean = json.dumps(receipt())
        self.assertEqual(self.run_main(clean, "1")[0], 2)
        self.assertEqual(self.run_main(clean, inventory="demo==2.0\n")[0], 2)

    def test_missing_or_invalid_files_exit_two(self):
        clean = json.dumps(receipt())
        for report, inventory in ((None, self.INVENTORY), (clean, None), (clean, "")):
            with self.subTest(report=report, inventory=inventory):
                status, out = self.run_main(report, inventory=inventory)
                self.assertEqual(status, 2)
                self.assertIn("UNKNOWN", out)


if __name__ == "__main__":
    unittest.main()
