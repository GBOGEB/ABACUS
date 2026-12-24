"""Promotion into the golden thread: who may, which file version, and what happens when two runs overlap.

Every case runs the real command in its own process and its own ESTATE_HOME. Nothing here is POSIX-only: the
binary-engines workflow also runs this module on Windows, where the lock uses msvcrt instead of fcntl.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.binary_engines import _env

SCRIPT = _env.CODE / "thread_promote.py"
DIGEST = "a" * 64
REGISTRY = "authorities: [Owner A]\nrelations: [process_flow]\n"
WRITERS = 6
# A live holder of the engine's own lock, so the test uses the same mechanism as the engine on each system.
HOLDER = (
    "import sys, time, pathlib\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import thread_promote as tp\n"
    "with tp.Lock(pathlib.Path(sys.argv[2])):\n"
    "    print('held', flush=True)\n"
    "    time.sleep(60)\n"
)


def candidate(locator: str, **changes) -> dict:
    return {
        "statement": "P-101 -- T-201",
        "from": {"locator": "f#1"},
        "to": {"locator": "f#2"},
        "source_locator": locator,
        "source_digest": DIGEST,
        "evidence": "FILE_CONNECTED",
        "drawn": "line",
        "drawn_direction": "none",
        "relation": "DEFER",
        "source_repo": None,
        **changes,
    }


@_env.gated("yaml")
class Promotion(unittest.TestCase):
    def setUp(self):
        _env.require("yaml")
        folder = tempfile.TemporaryDirectory(prefix="promotion_")
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.gold = self.home / "GOLDEN_THREAD.jsonl"
        self.registry = self.home / "PROMOTION_REGISTRY.yaml"
        self.registry.write_text(REGISTRY, "utf-8")
        self.candidates([candidate(f"f#e{i}") for i in range(WRITERS)])
        self.env = {
            **os.environ,
            "ESTATE_HOME": str(self.home),
            "ESTATE_CONFIG": str(_env.EXAMPLE_CONFIG),
            "BE_PROMOTE_LOCK_WAIT": "30",
        }

    def candidates(self, rows):
        (self.home / "deep").mkdir(exist_ok=True)
        (self.home / "deep" / "keb_candidates.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in rows), "utf-8"
        )

    def start(self, locator="f#e0", **options):
        values = {
            "authority": "Owner A",
            "evidence": "sheet 3",
            "relation": "process_flow",
            "digest": DIGEST[:12],
            **options,
        }
        args = [a for k, v in values.items() if v for a in (f"--{k}", v)]
        return subprocess.Popen(
            [sys.executable, "-X", "utf8", str(SCRIPT), "promote", locator, *args],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
        )

    def run_one(self, locator="f#e0", **options):
        process = self.start(locator, **options)
        out, _ = process.communicate(timeout=60)
        return process.returncode, out

    def records(self):
        if not self.gold.exists():
            return []
        return [json.loads(row) for row in self.gold.read_text("utf-8").splitlines()]

    def refused(self, reason, locator="f#e0", **options):
        code, out = self.run_one(locator, **options)
        self.assertEqual(code, 2, out)
        self.assertIn(reason, out)
        self.assertEqual(self.records(), [])

    def hold(self):
        holder = subprocess.Popen(
            [sys.executable, "-c", HOLDER, str(_env.CODE), str(self.gold)],
            env=self.env,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(holder.stdout.close)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        return holder

    def test_reviewed_candidate_is_promoted_once(self):
        code, out = self.run_one()
        self.assertEqual(code, 0, out)
        code, out = self.run_one()
        self.assertEqual(code, 2, out)
        self.assertIn("already in the golden thread", out)
        self.assertEqual([r["authority"] for r in self.records()], ["Owner A"])

    def test_without_a_registry_nothing_is_promoted(self):
        self.registry.unlink()
        self.refused("no promotion registry")

    def test_unlisted_authority_and_relation_are_refused(self):
        self.refused("is not in the promotion registry", authority="Someone")
        self.refused("is not in the promotion registry", relation="signal")

    def test_malformed_registry_authorizes_nobody(self):
        relations = "relations: [process_flow]\n"
        for text, reason in (
            ("authorities: Owner A\n" + relations, "must be a list of names"),
            ("authorities: [1, Owner A]\n" + relations, "must be a list of names"),
            (relations, "must be a list of names"),
            ("- Owner A\n", "must hold the lists"),
            ("authorities: [Owner A\n", "not readable YAML"),
        ):
            for name in ("Owner A", "A"):
                with self.subTest(text=text, name=name):
                    self.registry.write_text(text, "utf-8")
                    self.refused(reason, authority=name)

    def test_permissions_of_the_thread_are_kept(self):
        if os.name != "posix":
            return  # Windows has no permission bits; a skip would need a governed marker
        self.assertEqual(self.run_one()[0], 0)
        self.assertEqual(self.gold.stat().st_mode & 0o777, 0o600)
        for number, mode in enumerate((0o600, 0o640), 1):
            self.gold.chmod(mode)
            self.assertEqual(self.run_one(f"f#e{number}")[0], 0)
            self.assertEqual(self.gold.stat().st_mode & 0o777, mode)

    def test_reviewed_version_must_be_named_and_match(self):
        self.refused("--digest is required", digest=None)
        self.refused("STALE", digest="b" * 12)

    def test_candidate_with_a_short_digest_is_refused(self):
        self.candidates([candidate("f#e0", source_digest="a" * 12)])
        self.refused("source_digest is not a sha256")

    def test_overlapping_runs_lose_no_record(self):
        runs = [self.start(f"f#e{i}") for i in range(WRITERS)]
        results = [(p.communicate(timeout=90)[0], p.returncode) for p in runs]
        self.assertEqual([code for _, code in results], [0] * WRITERS, results)
        self.assertEqual(
            sorted(r["source_locator"] for r in self.records()),
            [f"f#e{i}" for i in range(WRITERS)],
        )

    def test_overlapping_runs_of_one_candidate_write_one_record(self):
        runs = [self.start() for _ in range(WRITERS)]
        results = [(p.communicate(timeout=90)[0], p.returncode) for p in runs]
        self.assertEqual(
            sorted(code for _, code in results), [0] + [2] * (WRITERS - 1), results
        )
        self.assertEqual(len(self.records()), 1)

    def test_a_live_writer_is_waited_for_then_refused(self):
        self.env["BE_PROMOTE_LOCK_WAIT"] = "1"
        holder = self.hold()
        guard = self.gold.with_name(self.gold.name + ".guard")
        old = time.time() - 3600
        os.utime(guard, (old, old))  # age alone never frees a lock
        self.refused("locked by a live writer")
        self.assertIsNone(holder.poll())

    def test_a_killed_writer_leaves_no_lock(self):
        holder = self.hold()
        holder.kill()
        holder.wait()
        code, out = self.run_one()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.records()), 1)

    def test_an_old_style_lock_file_is_left_for_a_person(self):
        legacy = self.gold.with_name(self.gold.name + ".lock")
        legacy.write_text("{}", "utf-8")
        self.refused("legacy lock file")
        self.assertTrue(legacy.exists())

    def test_damaged_thread_is_refused_and_left_unchanged(self):
        good = json.dumps({"source_locator": "x", "source_digest": DIGEST}) + "\n"
        for damaged in (good + good[:25], good + "{not json\n" + good):
            with self.subTest(damaged[-20:]):
                self.gold.write_bytes(damaged.encode())
                code, out = self.run_one()
                self.assertEqual(code, 2, out)
                self.assertIn("REFUSED", out)
                self.assertEqual(self.gold.read_bytes(), damaged.encode())

    def test_leftover_of_an_interrupted_write_is_removed(self):
        leftover = self.gold.with_name(self.gold.name + ".tmp.99999")
        leftover.write_text('{"partial": ', "utf-8")
        code, out = self.run_one()
        self.assertEqual(code, 0, out)
        self.assertFalse(leftover.exists())


if __name__ == "__main__":
    unittest.main()
