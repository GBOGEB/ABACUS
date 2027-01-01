"""Reader regressions for VSDX connectors and XLSX formulas (BE-W09-A, BE-W23-C, BE-W26-B).

Each case is a synthetic package from ``_package_fixtures``. The readers must say what they could not read or bind;
a wrong connector end, a skipped sheet or an uncalculated formula is never reported as a normal result.
"""

from __future__ import annotations

import unittest
import zipfile

from tests.binary_engines import _env
from tests.binary_engines import _package_fixtures as fx


def _file(name, packages):
    folder = _env.BASE / "package_fixtures"
    folder.mkdir(parents=True, exist_ok=True)
    return fx.write(folder / name, packages[name])


def read_vsdx(name):
    return _env.engine("deep_graph").read_vsdx(_file(name, fx.VSDX))


def probe_xlsx(name):
    return _env.engine("estate_probe").probe_xlsx(_file(name, fx.XLSX))


def edge(g, eid="p1:3"):
    return next(e for e in g["edges"] if e["id"] == eid)


@_env.gated("yaml", "lxml", kernels=True)
class VsdxReader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _env.require("yaml", "lxml")
        _env.require_kernels()

    def test_v01_native_two_node(self):
        e = edge(read_vsdx("v01_bound_two_node.vsdx"))
        self.assertEqual(
            (e["src"], e["dst"], e["how"], e["evidence"]),
            ("p1:1", "p1:2", "bound", "FILE_CONNECTED"),
        )

    def test_v02_unsupported_fromcell_not_a_destination(self):
        e = edge(read_vsdx("v02_unsupported_fromcell.vsdx"))
        self.assertNotEqual(
            e["dst"], "p1:2", "a control-handle Connect was read as the EndX glue"
        )
        self.assertNotEqual(e["how"], "bound")
        self.assertNotEqual(e["evidence"], "FILE_CONNECTED")

    def test_v03_dangling_tosheet_not_bound(self):
        g = read_vsdx("v03_dangling_tosheet.vsdx")
        e, ids = edge(g), {n["id"] for n in g["nodes"]}
        self.assertNotIn(
            e["dst"], {"p1:99"}, "endpoint names a shape that does not exist"
        )
        self.assertNotEqual(e["how"], "bound")
        self.assertNotEqual(e["evidence"], "FILE_CONNECTED")
        self.assertTrue(all(x in ids for x in (e["src"], e["dst"]) if x))

    def test_v04_nonconsecutive_page_names(self):
        g = read_vsdx("v04_nonconsecutive_pages.vsdx")
        self.assertEqual(
            {p["id"]: p["name"] for p in g["pages"]}, {"p1": "Alpha", "p3": "Gamma"}
        )

    def test_v05a_nested_group_offsets(self):
        g = read_vsdx("v05_nested_groups.vsdx")
        leaf = next(n for n in g["nodes"] if n["id"] == "p1:12")
        self.assertEqual([round(v, 9) for v in leaf["bbox"]], [5.5, 5.5, 1.0, 1.0])

    def test_v05b_rotation_not_silently_ignored(self):
        g = read_vsdx("v05_rotated_group.vsdx")
        signalled = any(n.get("angle") for n in g["nodes"]) or any(
            "rotat" in s.lower() for s in g["notes"]
        )
        self.assertTrue(
            signalled, "a rotated group is placed as if unrotated and nothing says so"
        )

    def test_v06_inherited_geometry_not_a_snap_target(self):
        g = read_vsdx("v06_master_inherited_geometry.vsdx")
        e = edge(g)
        self.assertNotEqual(
            e["dst"],
            "p1:4",
            "a zero-size box (size held by its master) won the geometric snap",
        )
        m = next(n for n in g["nodes"] if n["id"] == "p1:4")
        self.assertEqual(m.get("geometry"), "master_inherited_unread")

    def test_v07_mixed_provenance_kept_per_end(self):
        e = edge(read_vsdx("v07_mixed_provenance.vsdx"))
        self.assertEqual((e["src"], e["dst"]), ("p1:1", "p1:2"))
        self.assertNotEqual(
            e["how"],
            "bound",
            "a drawn-only end must not lift the edge to FILE_CONNECTED",
        )
        self.assertEqual(
            e.get("src_end"), "file", "the natively glued end lost its provenance"
        )
        self.assertEqual(e.get("dst_end"), "shape")

    def test_invariant_bound_means_both_ends_native_and_resolvable(self):
        for f in sorted(fx.VSDX):
            g = read_vsdx(f)
            ids = {n["id"] for n in g["nodes"]}
            for e in g["edges"]:
                if e["how"] == "bound":
                    with self.subTest(fixture=f, edge=e["id"]):
                        self.assertIn(e["src"], ids)
                        self.assertIn(e["dst"], ids)


@_env.gated("yaml", "lxml")
class XlsxFormulas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _env.require("yaml", "lxml")
        cls.ep = _env.engine("estate_probe")

    def test_x01_counts_shared_formulas(self):
        self.assertEqual(probe_xlsx("x01_cached_shared.xlsx")["formulas"], 4)

    def test_x02_uncached_formulas_reported(self):
        r = probe_xlsx("x02_uncached.xlsx")
        self.assertEqual((r.get("formulas"), r.get("formulas_uncached")), (3, 3))
        self.assertEqual(
            probe_xlsx("x01_cached_shared.xlsx").get("formulas_uncached"), 0
        )

    def test_x03_cached_errors_reported(self):
        self.assertEqual(
            probe_xlsx("x03_cached_errors.xlsx").get("formula_errors"),
            {"#DIV/0!": 2, "#REF!": 1},
        )

    def test_x04_custom_part_names_found(self):
        r = probe_xlsx("x04_custom_part_names.xlsx")
        self.assertEqual(
            r["formulas"],
            7,
            "formulas in a worksheet part not named sheetN.xml were skipped",
        )

    def test_x05_per_sheet_by_name(self):
        r = probe_xlsx("x04_custom_part_names.xlsx")
        per = r.get("per_sheet") or {}
        self.assertEqual(
            {
                k: (v["formulas"], v["formulas_uncached"], v["dimension"])
                for k, v in per.items()
            },
            {"Inputs": (4, 0, "A1:B4"), "Out": (3, 3, "A1:B3")},
        )

    def test_x06_full_calc_on_load_flag(self):
        self.assertTrue(
            probe_xlsx("x06_full_calc_on_load.xlsx").get("full_calc_on_load")
        )
        self.assertFalse(probe_xlsx("x02_uncached.xlsx").get("full_calc_on_load"))

    def test_x07_truncation_reported(self):
        saved = self.ep.CAP
        try:
            self.ep.CAP = 200  # smaller than every worksheet part
            r = probe_xlsx("x01_cached_shared.xlsx")
        finally:
            self.ep.CAP = saved
        self.assertTrue(
            r.get("truncated_parts"),
            "a part was cut at the read cap and nothing says so",
        )

    def test_x08_existing_keys_unchanged(self):
        r = probe_xlsx("x01_cached_shared.xlsx")
        self.assertEqual(
            (r["sheets"], r["sheet_names"], r["hidden"], r["dimensions"]),
            (1, ["Calc"], 0, {"sheet1.xml": "A1:B4"}),
        )


@_env.gated("yaml", "lxml")
class XlsxRelationships(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _env.require("yaml", "lxml")

    def check(self, n, sheets, formulas):
        r = probe_xlsx(n)
        self.assertEqual((sorted(r["per_sheet"]), r["formulas"]), (sheets, formulas))
        return r

    def test_o1_conventional(self):
        self.check("o1_conventional.xlsx", ["A", "B"], 8)

    def test_o2_parent_directory_target(self):
        self.check("o2_parent_dir.xlsx", ["A", "B"], 8)

    def test_o3_prefixed_relationships(self):
        self.check("o3_prefixed_rels.xlsx", ["A", "B"], 8)

    def test_o4_missing_target_reported(self):
        r = self.check("o4_missing_target.xlsx", ["A"], 4)
        self.assertEqual(
            [u["sheet"] for u in r.get("unresolved_sheets") or []],
            ["B"],
            "a sheet went missing silently",
        )

    def test_o5_absolute_target(self):
        self.check("o5_absolute.xlsx", ["A", "B"], 8)

    def test_o6_target_outside_the_package_reported(self):
        r = self.check("o6_outside_package.xlsx", ["A"], 4)
        self.assertEqual([u["sheet"] for u in r["unresolved_sheets"]], ["B"])

    def test_o7_external_target_reported(self):
        r = self.check("o7_external.xlsx", ["A"], 4)
        self.assertEqual([u["sheet"] for u in r["unresolved_sheets"]], ["B"])

    def test_o8_duplicate_relationship_id_leaves_the_second_sheet_unresolved(self):
        r = self.check("o8_duplicate_id.xlsx", ["A"], 4)
        self.assertEqual([u["sheet"] for u in r["unresolved_sheets"]], ["B"])


@_env.gated("yaml", "lxml")
class OpcResolver(unittest.TestCase):
    """The shared resolver names every relationship it cannot resolve."""

    @classmethod
    def setUpClass(cls):
        _env.require("yaml", "lxml")
        cls.opc = _env.engine("opc")

    def issues(self, name):
        with zipfile.ZipFile(_file(name, fx.XLSX)) as zf:
            return self.opc.relationships(zf, "xl/workbook.xml")[1]

    def test_each_kind_of_issue_is_named(self):
        for name, why in {
            "o4_missing_target.xlsx": "missing_part",
            "o6_outside_package.xlsx": "outside_package",
            "o8_duplicate_id.xlsx": "duplicate_id",
        }.items():
            with self.subTest(name):
                self.assertEqual([i["why"] for i in self.issues(name)], [why])

    def test_missing_id_is_an_issue(self):
        parts = dict(fx.XLSX["o1_conventional.xlsx"])
        rels = "xl/_rels/workbook.xml.rels"
        parts[rels] = parts[rels].replace('Id="rId2" ', "")
        with zipfile.ZipFile(
            _file("o9_missing_id.xlsx", {"o9_missing_id.xlsx": parts})
        ) as zf:
            _, issues = self.opc.relationships(zf, "xl/workbook.xml")
        self.assertEqual([i["why"] for i in issues], ["missing_id"])

    def test_part_without_relationships(self):
        with zipfile.ZipFile(_file("o1_conventional.xlsx", fx.XLSX)) as zf:
            self.assertEqual(
                self.opc.relationships(zf, "xl/worksheets/sheet1.xml"), ({}, [])
            )

    def test_target_edge_cases(self):
        r = self.opc.resolve
        self.assertIsNone(r("xl/workbook.xml", ""))
        self.assertIsNone(r("workbook.xml", "."))
        self.assertEqual(
            r("xl/workbook.xml", "work%20sheets/a.xml"), "xl/work sheets/a.xml"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
