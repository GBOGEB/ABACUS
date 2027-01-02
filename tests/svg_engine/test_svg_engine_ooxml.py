"""SVG-ENGINE OOXML adapter: PowerPoint frame model, font chain and W1 inventory.

``data/powerpoint_com_oracle_fixture.json`` is PowerPoint 16.0's own answer (through COM) for the synthetic
fixture built by ``DMAIC_V3.svg_engine.fixtures.make_group_font_fixture``. CI has no PowerPoint, so this file is the
oracle; regenerate it on Windows with ``DMAIC_V3/svg_engine/oracles/ppt_com_oracle.ps1`` if the fixture changes.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from tests.svg_engine.conftest import require

require("lxml", "pptx")
from DMAIC_V3.svg_engine import fixtures, ooxml_geometry, ooxml_inventory, ooxml_qa

ORACLE = Path(__file__).parent / "data" / "powerpoint_com_oracle_fixture.json"


@pytest.fixture(scope="module")
def fixture_deck(tmp_path_factory):
    return fixtures.make_group_font_fixture(
        tmp_path_factory.mktemp("ooxml") / "group_font_fixture.pptx"
    )


def _frame(cx, cy, w, h, rot=0.0, fh=False, fv=False):
    return {"cx": cx, "cy": cy, "w": w, "h": h, "rot": rot, "fh": fh, "fv": fv}


def _grp(x, y, cx, cy):
    return {
        "x": x,
        "y": y,
        "cx": cx,
        "cy": cy,
        "chx": x,
        "chy": y,
        "chcx": cx,
        "chcy": cy,
    }


def test_frame_model_identity_group_leaves_child_unchanged():
    child = _frame(30, 20, 10, 4, rot=15)
    out = ooxml_geometry.map_into_frame(
        child, _grp(0, 0, 100, 50), _frame(50, 25, 100, 50)
    )
    assert out == pytest.approx({**child}, abs=1e-9)


def test_frame_model_flip_mirrors_about_frame_centre_and_negates_rotation():
    out = ooxml_geometry.map_into_frame(
        _frame(30, 20, 10, 4, rot=15),
        _grp(0, 0, 100, 50),
        _frame(50, 25, 100, 50, fh=True),
    )
    assert (out["cx"], out["cy"]) == pytest.approx((70, 20))
    assert out["rot"] == pytest.approx(345) and out["fh"] is True


def test_frame_model_non_uniform_scale_never_shears_a_rotated_child():
    # Group scaled 2x horizontally, 1x vertically; child rotated 30 deg keeps its rotation, sizes scale axis-wise.
    out = ooxml_geometry.map_into_frame(
        _frame(10, 10, 4, 2, rot=30), _grp(0, 0, 20, 20), _frame(20, 10, 40, 20)
    )
    assert out["rot"] == pytest.approx(30)
    assert (out["w"], out["h"]) == pytest.approx((8, 2))
    assert (out["cx"], out["cy"]) == pytest.approx((20, 10))


def test_frame_model_rotates_child_about_frame_centre():
    out = ooxml_geometry.map_into_frame(
        _frame(15, 5, 2, 2), _grp(0, 0, 20, 10), _frame(10, 5, 20, 10, rot=90)
    )
    assert (out["cx"], out["cy"]) == pytest.approx((10, 10))
    assert out["rot"] == pytest.approx(90)
    assert math.isfinite(out["cx"])


def test_fixture_geometry_and_fonts_match_powerpoint(fixture_deck):
    adapter = ooxml_geometry.analyse(fixture_deck)
    oracle = json.loads(ORACLE.read_text(encoding="utf-8-sig"))
    res = ooxml_qa.compare_with_oracle(adapter, oracle, tol_mm=0.05)
    assert res["result"] == "PASS", res["failures"]
    assert res["compared"] == 11
    assert res["max_d_centre_mm"] <= 0.001
    assert sum("font_oracle" in r for r in res["rows"]) == 11
    assert adapter["max_group_depth"] == 3
    assert {o["name"] for o in adapter["out_of_slide"]} == {"R_overflow"}
    assert {"run.rPr", "shape.style.fontRef", "master.txStyles.titleStyle"} <= set(
        adapter["font_resolution_sources"]
    )


def test_oracle_mismatch_is_reported(fixture_deck):
    adapter = ooxml_geometry.analyse(fixture_deck)
    oracle = json.loads(ORACLE.read_text(encoding="utf-8-sig"))
    oracle["shapes"] = [dict(s) for s in oracle["shapes"]]
    moved = next(s for s in oracle["shapes"] if s["name"] == "R_in_b")
    moved["left_mm"] += 1.0
    res = ooxml_qa.compare_with_oracle(adapter, oracle)
    assert res["result"] == "FAIL" and [f["name"] for f in res["failures"]] == [
        "R_in_b"
    ]


def test_w1_inventory_regression_against_w2_adapter(fixture_deck):
    w1 = ooxml_inventory.enhanced_pptx(fixture_deck)
    assert w1["slide_count"] == 2 and w1["native_group_count"] == 3
    reg = ooxml_qa.compare_w1_w2(w1, ooxml_geometry.analyse(fixture_deck))
    # Top-level, unrotated objects must agree; grouped children carry child-space offsets in W1.
    assert reg["compared"] > 0 and not reg["missing_in_w2"]
    bridge = ooxml_inventory.review_bridge(
        w1,
        ooxml_inventory.slide_size_emu(fixture_deck),
        anchor_patterns={"title": r"Title inherits"},
    )
    assert [c["native_id"] for c in bridge["position_out_of_bounds_candidates"]] == [
        "9"
    ]
    assert bridge["anchors"][0]["native_annotation_slides"] == [2]


def test_rels_normalise_absolute_internal_targets(tmp_path):
    """``Target="/ppt/..."`` is package-rooted and must map to the ZIP part name without a leading slash."""
    import zipfile

    pres = (
        '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:sldSz cx="9144000" cy="6858000"/></p:presentation>'
    )
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://x/slideLayout" Target="/ppt/slideLayouts/slideLayout1.xml"/>'
        '<Relationship Id="rId2" Type="http://x/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
        '<Relationship Id="rId3" Type="http://x/hyperlink" Target="https://e.x/a" TargetMode="External"/>'
        "</Relationships>"
    )
    path = tmp_path / "abs.pptx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ppt/presentation.xml", pres)
        z.writestr("ppt/slides/_rels/slide1.xml.rels", rels)
    got = ooxml_geometry.Deck(path).rels("ppt/slides/slide1.xml")
    assert got["rId1"] == ("slideLayout", "ppt/slideLayouts/slideLayout1.xml")
    assert got["rId2"] == ("slideMaster", "ppt/slideMasters/slideMaster1.xml")
    assert got["rId3"] == ("hyperlink", "https://e.x/a")


def test_resolve_font_uses_paragraph_default_run_properties():
    """``a:pPr/a:defRPr/a:latin`` overrides list styles when the run has no ``a:rPr/a:latin``."""
    from lxml import etree as _et

    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    sp = _et.fromstring(
        f'<p:sp xmlns:p="{p}" xmlns:a="{a}"><p:nvSpPr><p:nvPr/></p:nvSpPr><p:txBody>'
        '<a:lstStyle><a:lvl1pPr><a:defRPr><a:latin typeface="ListFont"/></a:defRPr></a:lvl1pPr></a:lstStyle>'
        '<a:p><a:pPr><a:defRPr><a:latin typeface="ParaFont"/></a:defRPr></a:pPr>'
        "<a:r><a:rPr/><a:t>x</a:t></a:r></a:p></p:txBody></p:sp>"
    )
    run = sp.find(".//a:r", {"a": a})

    class _Deck:
        pres = _et.fromstring(f'<p:presentation xmlns:p="{p}"/>')

    out = ooxml_geometry.resolve_font(_Deck(), sp, run, 1, {"theme": {}})
    assert out["declared"] == "ParaFont"
    assert out["resolved_by"] == "paragraph.pPr.defRPr"


def _reordered_deck(path):
    """Two slides in reverse file order, plus one slide part the presentation no longer lists."""
    from pptx import Presentation
    from pptx.util import Mm

    prs = Presentation()
    for text in ("first made", "second made", "removed"):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        slide.shapes.add_textbox(Mm(20), Mm(20), Mm(50), Mm(10)).text_frame.text = text
    order = prs.slides._sldIdLst
    order.remove(order[2])  # the part stays in the package
    order.insert(0, order[1])
    prs.save(path)
    return path


def test_inventory_numbers_slides_in_presentation_order(tmp_path):
    deck = _reordered_deck(tmp_path / "reordered.pptx")
    w1, w2 = ooxml_inventory.enhanced_pptx(deck), ooxml_geometry.analyse(deck)
    assert [(s["number"], s["text"]) for s in w1["slides"]] == [
        (1, "second made"),
        (2, "first made"),
    ]
    assert [s["part"] for s in w1["slides"]] == [s["part"] for s in w2["slides"]]
    assert w1["unlisted_slide_parts"] == ["ppt/slides/slide3.xml"]


def test_review_bridge_ignores_group_local_coordinates():
    def shape(sid, x, y, parents=()):
        return {
            "native_id": sid,
            "type": "sp",
            "parent_group_ids": list(parents),
            "geometry_emu": {"off": {"x": x, "y": y}, "ext": {"cx": 100, "cy": 100}},
        }

    shapes = [shape("g", 500, 500), shape("c", -50, -50, ["g"]), shape("d", 510, 500)]
    bridge = ooxml_inventory.review_bridge(
        {"slides": [{"number": 1, "text": "", "shapes": shapes}]}, (1000, 1000)
    )
    assert bridge["position_out_of_bounds_candidates"] == []
    assert [
        o["native_ids"] for o in bridge["intended_or_unintended_overlap_candidates"]
    ] == [["g", "d"]]
    assert bridge["native_object_positions"] == 2
    assert bridge["group_children_not_checked"] == 1
