"""Portable wave-claims kit tests (synthetic data only; ships in the MIP kit).

Exercises the validator, the federation roll-up, the proposer and the CLI
without reading any repository-specific register or claims file, so every
member repo that copies the kit runs the same proof.
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import wave_claims as wc

RULES = wc.load_naming_rules()
SCHEMA = RULES["claims_schema"]


def doc(repo, owns=(), participates=()):
    return {
        "schema": SCHEMA,
        "repo": repo,
        "owns": list(owns),
        "participates": list(participates),
    }


def claim(n, slug="DECK", **extra):
    base = {"key": f"QPS:W{n:03d}", "name": f"W{n:03d}_{slug}", "status": "ACTIVE"}
    base.update(extra)
    return base


def codes(found):
    return sorted(f["code"] for f in found)


def run(*cmd, cwd):
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True)


class Helpers(unittest.TestCase):
    def test_tag_digest_and_lists(self):
        self.assertEqual(wc.tag(" W364_ICD "), "w364-icd")
        self.assertEqual(wc.digest("W364_ICD"), wc.digest("w364-icd"))
        self.assertEqual(wc.as_list(None), [])
        self.assertEqual(wc.as_list("x"), ["x"])
        self.assertEqual(sorted(wc.as_list({"a", "b"})), ["a", "b"])

    def test_key_number(self):
        self.assertEqual(wc.key_number("QPS:W364"), 364)
        self.assertIsNone(wc.key_number("BOOT:Wave-0"))
        self.assertIsNone(wc.key_number("QPS:W3640"))
        self.assertIsNone(wc.key_number("not a key"))

    def test_slug_and_overlap(self):
        self.assertEqual(wc.slug_of("W364_ICD_FAMILY", RULES), "ICD_FAMILY")
        self.assertIsNone(wc.slug_of("bad", RULES))
        self.assertTrue(wc._overlaps("triage/w364", "triage/w364/sub/"))
        self.assertFalse(wc._overlaps("triage/w364", "triage/w3645"))


class Validate(unittest.TestCase):
    def check(self, *owns, participates=(), repo="R", private=False):
        return wc.validate_claims(doc(repo, owns, participates), RULES, repo, private)

    def test_schema_and_repo_identity(self):
        self.assertEqual(codes(wc.validate_claims({}, RULES, "R")), ["C0_SCHEMA"])
        self.assertEqual(codes(wc.validate_claims(None, RULES, "R")), ["C0_SCHEMA"])
        found = wc.validate_claims(doc("OTHER", [claim(364)]), RULES, "R")
        self.assertEqual(codes(found), ["C0_REPO"])

    def test_name_rules(self):
        self.assertIn("C1_KEY", codes(self.check({"key": "W364", "name": "x"})))
        self.assertIn("C2_NAME", codes(self.check(claim(364, slug="x y"))))
        too_long = "A_" * 30 + "B"
        self.assertIn("C2_NAME", codes(self.check(claim(364, slug=too_long))))
        self.assertIn(
            "C3_NAME_NUMBER",
            codes(
                self.check({"key": "QPS:W364", "name": "W365_X", "status": "ACTIVE"})
            ),
        )
        self.assertIn("C4_RESERVED", codes(self.check(claim(364, slug="FINAL"))))
        self.assertIn("C5_STATUS", codes(self.check(claim(364, status="DONE"))))
        boot = {"key": "BOOT:Wave-0", "name": "W000_X", "status": "HOLD"}
        self.assertIn("C2_NAME", codes(self.check(boot)))
        self.assertEqual(
            self.check({"key": "BOOT:Wave-0", "name": "Wave-0", "status": "HOLD"}), []
        )

    def test_alias_rules(self):
        many = [f"a{i}" for i in range(9)]
        self.assertIn("C6_ALIAS", codes(self.check(claim(364, aliases=many))))
        self.assertIn("C6_ALIAS", codes(self.check(claim(364, aliases=["Bad_Alias"]))))
        self.assertIn(
            "C7_ALIAS_NUMBER", codes(self.check(claim(364, aliases=["see-w370"])))
        )
        self.assertEqual(self.check(claim(364, aliases=["w364-plan"])), [])
        self.assertIn(
            "D3_ALIAS_CLASH", codes(self.check(claim(364, aliases=["w364-deck"])))
        )

    def test_private_messages_redact_names(self):
        found = self.check(
            claim(364, slug="x y", aliases=["Secret_Alias"]), private=True
        )
        text = yaml.safe_dump(found).lower()
        self.assertNotIn("secret", text)
        self.assertNotIn("x y", text)

    def test_parent_key_and_duplicates(self):
        self.assertIn("C1_KEY", codes(self.check(claim(364, parent="W363"))))
        self.assertIn(
            "D1_DUP_OWNER", codes(self.check(claim(364), claim(364, slug="OTHER")))
        )

    def test_participation_rules(self):
        found = self.check(
            claim(364),
            participates=[
                {"key": "W113", "role": "receiver"},
                {"key": "QPS:W113", "role": "boss"},
                {"key": "QPS:W364", "role": "reviewer"},
            ],
        )
        self.assertEqual(codes(found), ["C1_KEY", "C8_ROLE", "C8_ROLE"])

    def test_path_overlap_needs_lineage(self):
        outer = claim(364, paths=["triage/w364/"])
        inner = claim(365, slug="SUB", paths=["triage/w364/sub/"], parent="QPS:W364")
        stray = claim(366, slug="STRAY", paths=["triage/w364/x"])
        self.assertEqual(self.check(outer, inner), [])
        self.assertEqual(codes(self.check(outer, inner, stray)), ["D5_PATH_OVERLAP"])


class Rollup(unittest.TestCase):
    def roll(self, sets, observed, lineage=()):
        return wc.rollup(sets, observed, set(lineage), RULES)

    def test_contested_names_aliases_and_slugs(self):
        sets = {
            "A": (doc("A", [claim(113, slug="MESH", aliases=["mesh-x"])]), False),
            "B": (doc("B", [claim(113, slug="DOW"), claim(200, slug="MESH")]), False),
            "C": (
                doc(
                    "C",
                    [claim(364, aliases=["mesh-x"])],
                    [{"key": "QPS:W113", "role": "receiver"}],
                ),
                True,
            ),
        }
        observed = {"QPS:W113": {"A", "B", "C"}, "QPS:W200": {"B"}, "QPS:W364": {"C"}}
        claims, found, census = self.roll(sets, observed)
        self.assertEqual(claims["QPS:W113"]["owner"], "CONTESTED")
        self.assertEqual(claims["QPS:W113"]["participants"], {"C": "receiver"})
        got = {(f["code"], f["key"]) for f in found}
        self.assertIn(("D1_DUP_OWNER", "QPS:W113"), got)
        self.assertIn(("D3_ALIAS_CLASH", "QPS:W364"), got)
        self.assertIn(("D4_SLUG_NO_LINEAGE", "QPS:W200"), got)
        self.assertEqual(census["contested_keys"], 1)
        rec = claims["QPS:W364"]
        self.assertIn("name_sha256", rec)
        self.assertIn("alias_sha256", rec)
        self.assertNotIn("name", rec)

    def test_name_reuse_and_public_record(self):
        sets = {
            "A": (
                doc(
                    "A",
                    [
                        claim(
                            300,
                            slug="X",
                            aliases=["x-plan"],
                            paths=["p/w300/"],
                            parent="QPS:W299",
                        )
                    ],
                ),
                False,
            ),
            "B": (
                doc("B", [{"key": "QPS:W301", "name": "W300_X", "status": "ACTIVE"}]),
                False,
            ),
        }
        claims, found, _ = self.roll(sets, {"QPS:W300": {"A"}, "QPS:W301": {"B"}})
        self.assertIn("D2_NAME_REUSE", codes(found))
        self.assertEqual(claims["QPS:W300"]["aliases"], ["x-plan"])
        self.assertEqual(claims["QPS:W300"]["paths"], ["p/w300/"])
        self.assertEqual(claims["QPS:W300"]["parent"], ["QPS:W299"])

    def test_lineage_numbering_and_overlap_census(self):
        sets = {
            "R": (
                doc(
                    "R",
                    [
                        claim(364, slug="ICD", status="CLOSED"),
                        claim(366, slug="ICD"),
                        claim(50, slug="HOLE"),
                        claim(382, slug="PLANT_SYNC"),
                    ],
                    [{"key": "QPS:W900", "role": "consumer"}],
                ),
                False,
            )
        }
        observed = {"QPS:W364": {"R", "Q"}, "QPS:W366": {"R"}, "QPS:W381": {"R"}}
        _, found, census = self.roll(sets, observed, [("QPS:W366", "QPS:W364")])
        got = codes(found)
        self.assertNotIn("D4_SLUG_NO_LINEAGE", got)
        self.assertIn("N1_BACKFILL", got)
        self.assertIn("O1_UNDECLARED_PARTICIPANT", got)
        self.assertIn("O2_ORPHAN_PARTICIPATION", got)
        self.assertEqual(census["next_free"], {"QPS": "W383"})
        self.assertEqual(census["undeclared_participants"], 1)
        self.assertEqual(census["claimed_unobserved"], 2)

    def test_invalid_claims_file_is_reported_not_crashing(self):
        _, found, census = self.roll({"R": ({"schema": "bad"}, False)}, {})
        self.assertEqual(codes(found), ["C0_SCHEMA"])
        self.assertEqual(census["claimed_keys"], 0)


class Propose(unittest.TestCase):
    def test_wave_segment_and_slugs(self):
        self.assertEqual(
            wc._wave_segment("triage/w368/x", 368), ("triage/w368/", "w368")
        )
        self.assertIsNone(wc._wave_segment("triage/shared", 368))
        self.assertEqual(
            wc._slug_from_text("QPS_W368_COOLDOWN_v2", 368, RULES), "COOLDOWN"
        )
        self.assertIsNone(wc._slug_from_text("W368_FINAL_v1", 368, RULES))

    def test_propose_from_register_and_tree(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            run("git", "init", "-q", cwd=repo)
            for rel in [
                "triage/w368/QPS_W368_COOLDOWN_FULL_REBUILD_v0.1.yaml",
                "triage/w368/sub/notes.md",
                "triage/w369/README.md",
                "triage/w372/plant_sync/data.yaml",
            ]:
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_text("x\n", encoding="utf-8")
            run("git", "add", ".", cwd=repo)
            run(
                "git",
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.invalid",
                "commit",
                "-qm",
                "f",
                cwd=repo,
            )
            register = {
                "waves": [
                    {
                        "key": "QPS:W368",
                        "namespace": "QPS",
                        "id": "W368",
                        "confidence": "exact",
                        "repos": {"R": {"paths": 2, "anchor": "triage/w368"}},
                    },
                    {
                        "key": "QPS:W369",
                        "namespace": "QPS",
                        "id": "W369",
                        "confidence": "exact",
                        "repos": {"R": {"paths": 1, "anchor": "triage/w369"}},
                    },
                    {
                        "key": "QPS:W370",
                        "namespace": "QPS",
                        "id": "W370",
                        "confidence": "exact",
                        "repos": {
                            "R": {"paths": 1, "anchor": "x"},
                            "S": {"paths": 1, "anchor": "y"},
                        },
                    },
                    {
                        "key": "QPS:W371",
                        "namespace": "QPS",
                        "id": "W371",
                        "confidence": "exact",
                        "repos": {
                            "R": {"paths": 1, "anchor": "x"},
                            "S": {"paths": 5, "anchor": "y"},
                        },
                    },
                    {
                        "key": "QPS:W372",
                        "namespace": "QPS",
                        "id": "W372",
                        "confidence": "exact",
                        "repos": {"R": {"paths": 1, "anchor": "triage/w372"}},
                    },
                    {
                        "key": "HYG:W3",
                        "namespace": "HYG",
                        "id": "W3",
                        "confidence": "exact",
                        "repos": {"R": {"paths": 9, "anchor": "g"}},
                    },
                ]
            }
            draft = wc.propose(register, "R", RULES, repo_path=repo)
            names = {c["key"]: c["name"] for c in draft["owns"]}
            self.assertEqual(names["QPS:W368"], "W368_COOLDOWN_FULL_REBUILD")
            self.assertEqual(names["QPS:W372"], "W372_PLANT_SYNC")
            self.assertEqual(draft["_proposal"]["needs_name"], ["QPS:W369"])
            self.assertEqual(draft["_proposal"]["contested_ties"], ["QPS:W370"])
            body = {k: v for k, v in draft.items() if k != "_proposal"}
            self.assertEqual(wc.validate_claims(body, RULES, "R"), [])
            plain = wc.propose(register, "R", RULES)
            self.assertIn("QPS:W368", plain["_proposal"]["needs_name"])


class ReviewFindings(unittest.TestCase):
    """Regression proofs for the kit 1.2.3 review findings."""

    def test_non_qps_claim_needs_its_native_name(self):
        for bad in (
            {"key": "BOOT:Wave-0", "status": "HOLD"},
            {"key": "BOOT:Wave-0", "name": "", "status": "HOLD"},
        ):
            found = wc.validate_claims(doc("R", [bad]), RULES, "R")
            self.assertIn("C2_NAME", codes(found))

    def test_local_slug_reuse_needs_declared_earlier_parent(self):
        a, b = claim(100, slug="ALPHA"), claim(101, slug="ALPHA")
        found = wc.validate_claims(doc("R", [a, b]), RULES, "R")
        self.assertEqual(codes(found), ["D4_SLUG_NO_LINEAGE"])
        self.assertEqual(found[0]["key"], "QPS:W101")
        ok = dict(b, parent="QPS:W100")
        self.assertEqual(wc.validate_claims(doc("R", [a, ok]), RULES, "R"), [])
        backwards = dict(a, parent="QPS:W101")
        found = wc.validate_claims(doc("R", [backwards, b]), RULES, "R")
        self.assertEqual(codes(found), ["D4_SLUG_NO_LINEAGE"])
        lineage = {"QPS:W101": {"QPS:W100"}}
        self.assertEqual(
            wc.validate_claims(doc("R", [a, b]), RULES, "R", lineage_parents=lineage),
            [],
        )

    def test_rollup_reports_local_slug_reuse_once(self):
        sets = {
            "R": (doc("R", [claim(100, slug="ALPHA"), claim(101, slug="ALPHA")]), False)
        }
        _, found, _ = wc.rollup(
            sets, {"QPS:W100": {"R"}, "QPS:W101": {"R"}}, set(), RULES
        )
        self.assertEqual(codes(found), ["D4_SLUG_NO_LINEAGE"])

    def test_allocation_must_not_skip_next_free(self):
        observed = {"QPS:W381": {"R"}}
        good = {"R": (doc("R", [claim(382, slug="A"), claim(383, slug="B")]), False)}
        _, found, census = wc.rollup(good, observed, set(), RULES)
        self.assertEqual(found, [])
        self.assertEqual(census["next_free"], {"QPS": "W384"})
        skip = {"R": (doc("R", [claim(382, slug="A"), claim(999, slug="B")]), False)}
        _, found, _ = wc.rollup(skip, observed, set(), RULES)
        self.assertEqual(
            [(f["code"], f["key"]) for f in found], [("N2_SKIP", "QPS:W999")]
        )

    def test_retired_names_and_aliases_stay_reserved(self):
        first = {
            "A": (
                doc(
                    "A",
                    [
                        claim(
                            300,
                            slug="LEGACY_PLANT",
                            status="CLOSED",
                            aliases=["legacy-plant"],
                        )
                    ],
                ),
                False,
            )
        }
        _, found, census = wc.rollup(first, {"QPS:W300": {"A"}}, set(), RULES)
        self.assertEqual(found, [])
        reserved = census["reserved"]
        self.assertEqual(
            {(e["kind"], e["key"]) for e in reserved},
            {("name", "QPS:W300"), ("alias", "QPS:W300")},
        )
        self.assertTrue(all(len(e["sha256"]) == 64 for e in reserved))
        # W300's claim is gone; a new key reuses its name and alias.
        later = {
            "B": (
                doc(
                    "B",
                    [
                        {
                            "key": "QPS:W301",
                            "name": "W300_LEGACY_PLANT",
                            "status": "ACTIVE",
                            "aliases": ["legacy-plant"],
                        }
                    ],
                ),
                False,
            )
        }
        _, found, census2 = wc.rollup(
            later, {"QPS:W301": {"B"}}, set(), RULES, reserved=reserved
        )
        got = {(f["code"], f["key"]) for f in found}
        self.assertIn(("D2_NAME_REUSE", "QPS:W301"), got)
        self.assertIn(("D3_ALIAS_CLASH", "QPS:W301"), got)
        self.assertTrue(
            {(e["kind"], e["key"]) for e in census2["reserved"]}
            >= {("name", "QPS:W300"), ("alias", "QPS:W300")}
        )
        # The original key may keep its own retired name.
        again = {
            "A": (doc("A", [claim(300, slug="LEGACY_PLANT", status="CLOSED")]), False)
        }
        _, found, _ = wc.rollup(
            again, {"QPS:W300": {"A"}}, set(), RULES, reserved=reserved
        )
        self.assertEqual(found, [])

    def test_paths_are_normalized_and_must_stay_in_the_repo(self):
        self.assertEqual(wc.normalize_path("./src//a/"), "src/a/")
        self.assertEqual(wc.normalize_path("src/a"), "src/a")
        for bad in ("/etc", "src/x/../a", "..", "C:/x", "src\\a", "", "."):
            self.assertIsNone(wc.normalize_path(bad), bad)
        unsafe = claim(364, paths=["src/x/../a", "/abs"])
        self.assertEqual(
            codes(wc.validate_claims(doc("R", [unsafe]), RULES, "R")),
            ["C9_PATH", "C9_PATH"],
        )
        # Syntactically different spellings of one prefix now overlap (D5).
        one = claim(364, paths=["src/a"])
        two = claim(365, slug="OTHER", paths=["./src//a/sub"])
        self.assertEqual(
            codes(wc.validate_claims(doc("R", [one, two]), RULES, "R")),
            ["D5_PATH_OVERLAP"],
        )


class ReviewFindingsCodex1248(unittest.TestCase):
    """CODEX#1248 Codex review, closed in kit 1.3.3."""

    def roll(self, sets, observed):
        claims, found, _ = wc.rollup(sets, observed, set(), RULES)
        return claims, found

    def test_null_entries_are_schema_violations_not_crashes(self):
        """r4439540881: owns: [null] and participates: [null] raised AttributeError."""
        for broken in (doc("A", owns=[None]), doc("A", participates=[None]), doc("A", owns=["text"])):
            with self.subTest(broken=broken):
                self.assertIn("C0_ENTRY", codes(wc.validate_claims(broken, RULES, "A")))
                _claims, found = self.roll({"A": (broken, False)}, {})
                self.assertIn("C0_ENTRY", codes(found))

    def test_private_claims_do_not_publish_parents(self):
        """r4439540918: a private claim's parent values reached the public register verbatim."""
        sets = {"A": (doc("A", [claim(301, slug="X", parent="QPS:W300")]), True)}
        claims, _ = self.roll(sets, {"QPS:W301": {"A"}})
        self.assertNotIn("parent", claims["QPS:W301"])
        self.assertEqual(claims["QPS:W301"]["parent_count"], 1)

    def test_proposals_defer_nested_boundaries(self):
        """r4439541096: unique slugs alone left nested boundaries that fail D5 when validated."""
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            run("git", "init", "-q", cwd=repo)
            for rel in ("triage/w368_cooldown/a.yaml", "triage/w368_cooldown/w369_rebuild/b.yaml"):
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_text("x\n", encoding="utf-8")
            run("git", "add", ".", cwd=repo)
            run("git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "f", cwd=repo)
            entry = lambda n, anchor: {"key": f"QPS:W{n}", "namespace": "QPS", "id": f"W{n}", "confidence": "exact",
                                       "repos": {"R": {"paths": 1, "anchor": anchor}}}
            register = {"waves": [entry(368, "triage/w368_cooldown"),
                                  entry(369, "triage/w368_cooldown/w369_rebuild")]}
            draft = wc.propose(register, "R", RULES, repo_path=repo)
            body = {k: v for k, v in draft.items() if k != "_proposal"}
            self.assertNotIn("D5_PATH_OVERLAP", codes(wc.validate_claims(body, RULES, "R")))
            self.assertEqual(draft["_proposal"]["boundary_conflicts"], ["QPS:W369"])


def gdoc(*waves, steward=None, schema=None):
    el = RULES["elevation"]
    return {
        "schema": schema or el["schema"],
        "steward": steward or el["steward"],
        "waves": list(waves),
    }


def gwave(n=60, slug="DOV_PCA_PULSE", **extra):
    base = {
        "key": f"QPS:W{n:03d}",
        "name": f"W{n:03d}_{slug}",
        "status": "HOLD",
        "maturity": "CONVERGED",
        "origin": "ORG/origin",
    }
    base.update(extra)
    return base


class Elevation(unittest.TestCase):
    """Federation-owned (elevated) waves: steward file rules and roll-up."""

    def test_clean_steward_file(self):
        self.assertEqual(wc.validate_global(gdoc(gwave(), gwave(61, "MIP")), RULES), [])

    def test_steward_file_rules(self):
        cases = [
            (gdoc(gwave(), schema="other/1"), "G0_SCHEMA"),
            ("not a mapping", "G0_SCHEMA"),
            (gdoc(gwave(), steward="ORG/other"), "G0_STEWARD"),
            (gdoc("not a mapping"), "G0_SCHEMA"),
            (gdoc(gwave(maturity="SETTLED")), "G1_MATURITY"),
            (gdoc(gwave(origin="origin")), "G2_ORIGIN"),
            (gdoc(gwave(paths=["dir/"])), "G3_GLOBAL_PATHS"),
            (gdoc(gwave(slug="FINAL")), "C4_RESERVED"),
            (gdoc(gwave(), gwave()), "D1_DUP_OWNER"),
        ]
        for d, code in cases:
            with self.subTest(code=code):
                self.assertIn(code, codes(wc.validate_global(d, RULES)))

    def test_rollup_records_federation_owner_origin_and_roles(self):
        sets = {
            "ORG/origin": (
                doc(
                    "ORG/origin", participates=[{"key": "QPS:W060", "role": "producer"}]
                ),
                True,
            ),
            "ORG/b": (
                doc("ORG/b", participates=[{"key": "QPS:W060", "role": "receiver"}]),
                False,
            ),
        }
        observed = {"QPS:W060": {"ORG/origin", "ORG/b"}}
        claims, found, census = wc.rollup(
            sets, observed, set(), RULES, global_doc=gdoc(gwave())
        )
        rec = claims["QPS:W060"]
        self.assertEqual(found, [])
        self.assertEqual(rec["owner"], RULES["elevation"]["owner"])
        self.assertEqual(
            (rec["scope"], rec["origin"], rec["maturity"]),
            ("global", "ORG/origin", "CONVERGED"),
        )
        self.assertEqual(
            rec["participants"], {"ORG/b": "receiver", "ORG/origin": "producer"}
        )
        self.assertEqual(
            census["elevated_keys"], {"total": 1, "by_maturity": {"CONVERGED": 1}}
        )

    def test_member_owning_an_elevated_wave_is_contested(self):
        sets = {"ORG/b": (doc("ORG/b", owns=[claim(60, "LOCAL")]), False)}
        claims, found, _ = wc.rollup(
            sets, {"QPS:W060": {"ORG/b"}}, set(), RULES, global_doc=gdoc(gwave())
        )
        self.assertEqual(claims["QPS:W060"]["owner"], "CONTESTED")
        d1 = [f for f in found if f["code"] == "D1_DUP_OWNER"]
        self.assertTrue(d1 and "elevated" in d1[0]["detail"])

    def test_origin_must_declare_the_origin_role(self):
        sets = {
            "ORG/origin": (
                doc(
                    "ORG/origin", participates=[{"key": "QPS:W060", "role": "receiver"}]
                ),
                True,
            )
        }
        _, found, _ = wc.rollup(
            sets, {"QPS:W060": {"ORG/origin"}}, set(), RULES, global_doc=gdoc(gwave())
        )
        self.assertEqual(codes(found), ["G4_ORIGIN_ROLE"])
        self.assertEqual(found[0]["severity"], "warning")

    def test_origin_omitting_the_wave_is_flagged(self):
        sets = {"ORG/origin": (doc("ORG/origin"), True)}
        _, found, _ = wc.rollup(
            sets, {"QPS:W060": {"ORG/origin"}}, set(), RULES, global_doc=gdoc(gwave())
        )
        g4 = [f for f in found if f["code"] == "G4_ORIGIN_ROLE"]
        self.assertEqual(len(g4), 1)
        self.assertIn("does not declare", g4[0]["detail"])

    def test_observed_origin_without_claims_file_is_flagged(self):
        _, found, _ = wc.rollup(
            {}, {"QPS:W060": {"ORG/origin"}}, set(), RULES, global_doc=gdoc(gwave())
        )
        g4 = [f for f in found if f["code"] == "G4_ORIGIN_ROLE"]
        self.assertEqual(len(g4), 1)
        self.assertIn("does not declare", g4[0]["detail"])

    def test_unscanned_origin_is_not_flagged(self):
        _, found, _ = wc.rollup({}, {}, set(), RULES, global_doc=gdoc(gwave()))
        self.assertNotIn("G4_ORIGIN_ROLE", codes(found))

    def test_malformed_steward_file_does_not_crash_rollup(self):
        for bad in ("not a mapping", [gwave()]):
            with self.subTest(bad=type(bad).__name__):
                _, found, _ = wc.rollup({}, {}, set(), RULES, global_doc=bad)
                self.assertIn("G0_SCHEMA", codes(found))

    def test_elevation_candidates(self):
        observed = {
            "QPS:W200": {"A/a", "B/b", "C/c"},
            "QPS:W201": {"A/a", "B/b"},
            "QPS:W202": {"A/a", "B/b", "C/c"},
        }
        sets = {"A/a": (doc("A/a", owns=[claim(202, "LOCAL")]), False)}
        _, _, census = wc.rollup(sets, observed, set(), RULES)
        cand = census["elevation_candidates"]
        self.assertEqual(cand["unowned"], ["QPS:W200"])
        self.assertEqual(cand["locally_owned"], ["QPS:W202"])
        self.assertEqual(census["elevated_keys"]["total"], 0)

    def test_validate_global_command(self):
        # In-process on purpose: no subprocess, so no new Bandit B603 debt
        # in consumers that ratchet it.
        def run(path):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = wc.main(["validate-global", str(path)])
            return code, out.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.yaml"
            bad.write_text(yaml.safe_dump(gdoc(gwave(maturity="?"))), encoding="utf-8")
            good = Path(tmp) / "good.yaml"
            good.write_text(yaml.safe_dump(gdoc(gwave())), encoding="utf-8")
            code, out = run(bad)
            self.assertEqual(code, 1)
            self.assertIn("G1_MATURITY", out)
            self.assertTrue(out.isascii())
            code, out = run(good)
            self.assertEqual(code, 0, out)
            self.assertIn("1 elevated, 0 errors", out)

    def test_cli_summaries_report_scalar_documents_without_traceback(self):
        # Kit 1.3.7: validate / validate-global must reach their normal report
        # and exit path for a scalar YAML document (cryoplant#2360 review).
        cases = (
            (["validate-global"], "G0_SCHEMA", "0 elevated"),
            (["validate", "--expected-repo", "GBOGEB/demo"], "C0_SCHEMA", "0 owned"),
        )
        for cmd, code_expected, needle in cases:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "scalar.yaml"
                path.write_text('"not a mapping"\n', encoding="utf-8")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = wc.main([*cmd, str(path)])
                self.assertEqual(code, 1, out.getvalue())
                self.assertIn(code_expected, out.getvalue())
                self.assertIn(needle, out.getvalue())


class ReviewFindingsKit136(unittest.TestCase):
    """Kit 1.3.6: allocation and reservation findings (CODEX#1273, cryoplant#2297 reviews)."""

    def test_every_claim_after_the_first_gap_is_a_skip(self):
        observed = {"QPS:W381": {"R"}}
        sets = {"R": (doc("R", [claim(383, slug="A"), claim(384, slug="B")]), False)}
        _, found, census = wc.rollup(sets, observed, set(), RULES)
        self.assertEqual(
            sorted((f["code"], f["key"]) for f in found),
            [("N2_SKIP", "QPS:W383"), ("N2_SKIP", "QPS:W384")],
        )
        self.assertEqual(census["next_free"], {"QPS": "W382"})  # the first gap

    def test_an_empty_federation_starts_at_its_published_next_free(self):
        _, found, census = wc.rollup({}, {}, set(), RULES)
        self.assertEqual(census["next_free"], {"QPS": "W010"})
        first = {"R": (doc("R", [claim(10, slug="START")]), False)}
        _, found, census = wc.rollup(first, {}, set(), RULES)
        self.assertEqual(found, [])
        self.assertEqual(census["next_free"], {"QPS": "W011"})
        skip = {"R": (doc("R", [claim(11, slug="START")]), False)}
        _, found, _ = wc.rollup(skip, {}, set(), RULES)
        self.assertEqual([(f["code"], f["key"]) for f in found], [("N2_SKIP", "QPS:W011")])

    def test_a_collided_name_is_reserved_to_neither_claimant(self):
        observed = {"QPS:W100": {"A"}, "QPS:W101": {"B"}}
        sets = {
            "A": (doc("A", [{"key": "QPS:W100", "name": "W100_SHARED", "status": "ACTIVE"}]), False),
            "B": (doc("B", [{"key": "QPS:W101", "name": "W100_SHARED", "status": "ACTIVE"}]), False),
        }
        _, found, census = wc.rollup(sets, observed, set(), RULES)
        self.assertIn("D2_NAME_REUSE", codes(found))
        held = {(r["sha256"], r["kind"]): r["key"] for r in census["reserved"]}
        name_keys = [k for (d, kind), k in held.items() if kind == "name" and k in ("QPS:W100", "QPS:W101")]
        self.assertEqual(name_keys, [], f"collided name reserved to {name_keys}")

    def test_reservation_does_not_depend_on_hash_order(self):
        script = (
            "import json,sys; sys.path.insert(0, 'scripts'); import wave_claims as wc;"
            "rules = wc.load_naming_rules();"
            "o = {'QPS:W100': {'A'}, 'QPS:W101': {'B'}};"
            "d = lambda r, k: {'schema': rules['claims_schema'], 'repo': r, 'participates': [],"
            " 'owns': [{'key': k, 'name': 'W100_SHARED', 'status': 'ACTIVE'}]};"
            "_, _, c = wc.rollup({'A': (d('A', 'QPS:W100'), False), 'B': (d('B', 'QPS:W101'), False)}, o, set(), rules);"
            "print(json.dumps(c['reserved'], sort_keys=True))"
        )
        outs = {
            subprocess.run(
                [sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, check=True,
                env={**os.environ, "PYTHONHASHSEED": str(seed)},
            ).stdout
            for seed in range(6)
        }
        self.assertEqual(len(outs), 1, outs)

    def test_a_reserved_key_keeps_its_one_canonical_name(self):
        observed = {"QPS:W300": {"R"}}
        first = {"R": (doc("R", [claim(300, slug="ALPHA")]), False)}
        _, found, census = wc.rollup(first, observed, set(), RULES)
        self.assertEqual(found, [])
        renamed = {"R": (doc("R", [claim(300, slug="BETA")]), False)}
        _, found, census = wc.rollup(renamed, observed, set(), RULES, reserved=census["reserved"])
        self.assertEqual([(f["code"], f["key"]) for f in found], [("D2_NAME_REUSE", "QPS:W300")])
        names = [r for r in census["reserved"] if r["kind"] == "name" and r["key"] == "QPS:W300"]
        self.assertEqual(len(names), 1, "the second name must not be reserved alongside the first")

    def rename_global(self, reserved, slug, **extra):
        doc_ = gdoc(gwave(slug=slug, **{"maturity": "DEVELOPING", **extra}))
        observed = {"QPS:W060": {"ORG/origin"}}
        _, found, census = wc.rollup(
            {}, observed, set(), RULES, reserved=reserved, global_doc=doc_
        )
        return codes(found), census["reserved"]

    def test_a_developing_title_may_be_renamed_once_while_on_hold(self):
        """Kit 1.3.8: elevation.maturity_enum allows one rename before HOLD ends."""
        got, first = self.rename_global(None, "WORKING")
        self.assertNotIn("D2_NAME_REUSE", got)
        got, second = self.rename_global(first, "SETTLED_NAME")
        self.assertNotIn("D2_NAME_REUSE", got)
        names = [r for r in second if r["kind"] == "name"]
        self.assertEqual({r["key"] for r in names}, {"QPS:W060"})
        self.assertEqual(len(names), 2, "both names stay reserved to the key")
        got, _ = self.rename_global(second, "THIRD_NAME")
        self.assertIn("D2_NAME_REUSE", got)

    def test_a_settled_or_converged_title_cannot_be_renamed(self):
        for extra in ({"status": "ACTIVE"}, {"maturity": "CONVERGED"}):
            with self.subTest(extra=extra):
                _, first = self.rename_global(None, "WORKING")
                got, _ = self.rename_global(first, "OTHER_NAME", **extra)
                self.assertIn("D2_NAME_REUSE", got)


class Cli(unittest.TestCase):
    def test_validate_and_propose_commands(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "claims.yaml"
            path.write_text(
                yaml.safe_dump(doc("GBOGEB/X", [claim(364)])), encoding="utf-8"
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    wc.main(["validate", str(path), "--expected-repo", "GBOGEB/X"]), 0
                )
            self.assertIn("1 owned, 0 errors", out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = wc.main(
                    ["validate", str(path), "--expected-repo", "GBOGEB/Y", "--private"]
                )
            self.assertEqual(code, 1)
            self.assertIn("C0_REPO", out.getvalue())
            register = Path(d) / "register.yaml"
            register.write_text(yaml.safe_dump({"waves": []}), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    wc.main(
                        ["propose", "--repo", "GBOGEB/X", "--register", str(register)]
                    ),
                    0,
                )
            self.assertEqual(yaml.safe_load(out.getvalue())["owns"], [])


if __name__ == "__main__":
    unittest.main()
