"""SVG-ENGINE W1 ingress and paint-run splitter on the synthetic layered SVG."""

from __future__ import annotations

import zipfile

import pytest

from tests.svg_engine.conftest import require

require("lxml")
from lxml import etree  # noqa: E402

from DMAIC_V3.svg_engine import fixtures, ingress, paint_runs  # noqa: E402


def test_layer_items_keep_native_ids_hierarchy_and_own_visibility(synthetic_root):
    layers = ingress.layer_items(synthetic_root)
    byid = {x["id"]: x for x in layers}
    assert [x["id"] for x in layers] == [
        "base",
        "base_detail_on",
        "base_detail_off",
        "annot",
        "annot_nested",
        "hidden_root",
        "hidden_root_child",
        "alt_scope",
    ]
    # Two layers share the label "Detail": identity must be the id, never the label.
    assert [x["id"] for x in layers if x["label"] == "Detail"] == [
        "base_detail_on",
        "base_detail_off",
    ]
    assert (
        byid["annot_nested"]["parent_id"] == "annot"
    )  # nested through an ordinary <g>
    assert byid["hidden_root"]["source_visible"] is False
    assert (
        byid["hidden_root_child"]["source_visible"] is True
    )  # own style, not ancestor-combined
    assert byid["hidden_root_child"]["path"] == ["Hidden root", "Child of hidden root"]


def test_paint_runs_split_at_nested_layers_in_source_order(synthetic_root):
    atoms, runs = paint_runs.paint_atoms(synthetic_root)
    assert [r["owner"] for r in runs] == [
        "base",
        "base_detail_on",
        "base",
        "base_detail_off",
        "annot",
        "annot_nested",
        "hidden_root",
        "hidden_root_child",
        "alt_scope",
    ]
    assert not any(r["owner"] == paint_runs.ROOT_OWNER for r in runs)
    assert len(atoms) == sum(len(r["atoms"]) for r in runs) == 9


def test_paint_outside_layers_is_owned_by_root():
    root = ingress.parse_svg(
        b'<svg xmlns="http://www.w3.org/2000/svg"><rect id="loose" width="1" height="1"/></svg>'
    )
    _, runs = paint_runs.paint_atoms(root)
    assert [r["owner"] for r in runs] == [paint_runs.ROOT_OWNER]


def test_isolated_svg_keeps_only_the_run_and_unhides_its_layers(synthetic_root):
    _, runs = paint_runs.paint_atoms(synthetic_root)
    hidden_child = next(r for r in runs if r["owner"] == "hidden_root_child")
    iso = etree.fromstring(paint_runs.isolated_svg(synthetic_root, hidden_child))
    ids = {e.get("id") for e in iso.iter() if isinstance(e.tag, str) and e.get("id")}
    assert (
        "r_hidden_child" in ids and "r_hidden_root" not in ids and "r_base" not in ids
    )
    assert "grad1" in ids  # defs are context, always kept
    for e in iso.iter():
        if e.get("id") in ("hidden_root", "hidden_root_child"):
            assert "display:none" not in (e.get("style") or "")


def test_load_svg_from_zip_and_hash(tmp_path):
    z = tmp_path / "source.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("drawing.svg", fixtures.synthetic_layered_svg())
        zf.writestr("notes.txt", "x")
    root, raw = ingress.load_svg(z)
    assert raw == fixtures.synthetic_layered_svg() and ingress.sha(raw) == ingress.sha(
        fixtures.synthetic_layered_svg()
    )
    assert len(ingress.layer_items(root)) == 8
    with zipfile.ZipFile(z, "a") as zf:
        zf.writestr("second.svg", fixtures.synthetic_layered_svg())
    with pytest.raises(ValueError, match="SVG_MEMBER_AMBIGUOUS"):
        ingress.load_svg(z)
    assert len(ingress.layer_items(ingress.load_svg(z, member="second.svg")[0])) == 8


@pytest.mark.parametrize(
    "svg, code",
    [
        (b'<svg><g id="twice"/><g id="twice"/></svg>', "SVG_DUPLICATE_ID"),
        (b'<svg><script id="x">bad</script></svg>', "SVG_UNSAFE_ELEMENT"),
        (
            b'<svg><image href="https://attacker.invalid/a.svg"/></svg>',
            "SVG_EXTERNAL_RESOURCE",
        ),
        (b'<svg><rect onclick="alert(1)"/></svg>', "SVG_EVENT_HANDLER"),
        (
            b'<svg><rect style="fill:url(https://attacker.invalid/p.svg#g)"/></svg>',
            "SVG_EXTERNAL_RESOURCE",
        ),
        (
            b"<svg><rect fill=\"url('file:///etc/passwd')\"/></svg>",
            "SVG_EXTERNAL_RESOURCE",
        ),
        (
            b"<svg><style>@import url(https://attacker.invalid/x.css);</style></svg>",
            "SVG_EXTERNAL_RESOURCE",
        ),
        (
            b'<svg><style><![CDATA[rect{fill:url( "http://a.invalid/p" )}]]></style></svg>',
            "SVG_EXTERNAL_RESOURCE",
        ),
        (
            b"<svg><style>rect{fill:u\\72l(http://a.invalid/p)}</style></svg>",
            "SVG_EXTERNAL_RESOURCE",
        ),
        (
            b'<svg><rect style="fill:u\\72l(http://a.invalid/p)"/></svg>',
            "SVG_EXTERNAL_RESOURCE",
        ),
        # The same escape in presentation attributes, as hex and as a plain character.
        (
            b'<svg><rect fill="u\\72l(https://a.invalid/p.svg#g)"/></svg>',
            "SVG_EXTERNAL_RESOURCE:fill",
        ),
        (
            b'<svg><rect clip-path="\\000075 r\\l(https://a.invalid/p.svg#g)"/></svg>',
            "SVG_EXTERNAL_RESOURCE:clip-path",
        ),
        # A bracket inside the quotes does not end the target.
        (
            b"<svg><rect fill='url(\")https://a.invalid/p\")'/></svg>",
            "SVG_EXTERNAL_RESOURCE:fill",
        ),
        # CSS closes an open bracket at the end of the value.
        (
            b'<svg><rect stroke="url(https://a.invalid/p.svg#g"/></svg>',
            "SVG_EXTERNAL_RESOURCE:stroke",
        ),
        # These functions load a plain string, without url().
        (
            b"<svg><rect style=\"mask-image:image-set('https://a.invalid/p' 1x)\"/></svg>",
            "SVG_EXTERNAL_RESOURCE:style",
        ),
    ],
)
def test_unsafe_svg_fails_closed(svg, code):
    with pytest.raises(ValueError, match=code):
        ingress.validate_native_svg(etree.fromstring(svg))


def test_local_css_references_stay_valid():
    svg = (
        b'<svg><defs><linearGradient id="g"/></defs><style>.a{fill:url(#g)}</style>'
        b'<rect style="fill:url(#g);stroke:url(\'#g\')" mask="url(#g)"/></svg>'
    )
    assert ingress.validate_native_svg(etree.fromstring(svg))["safe_inline_svg"] is True


@pytest.mark.parametrize(
    "tag", ["set", "animate", "animateTransform", "animateMotion", "animateColor"]
)
def test_animation_cannot_add_an_active_link(tag):
    svg = (
        f'<svg><a href="#"><{tag} attributeName="href" '
        'to="javascript:alert(1)"/><text>x</text></a></svg>'
    )
    with pytest.raises(ValueError, match="SVG_UNSAFE_ELEMENT:" + tag.lower()):
        ingress.validate_native_svg(etree.fromstring(svg))


def test_backslashes_outside_css_functions_stay_valid():
    svg = (
        b'<svg xmlns:i="urn:i" i:export-filename="C:\\drawings\\ff0000\\a.png">'
        b'<defs><linearGradient id="g"/></defs>'
        b'<text aria-label="A\\B" fill="url( #g )">A\\B</text></svg>'
    )
    assert ingress.validate_native_svg(etree.fromstring(svg))["safe_inline_svg"] is True


def test_entities_are_not_resolved():
    xxe = b'<?xml version="1.0"?><!DOCTYPE s [<!ENTITY e SYSTEM "file:///etc/hostname">]><svg><text>&e;</text></svg>'
    root = ingress.parse_svg(xxe)
    # The external entity stays an unresolved reference; no file content is read.
    assert "".join(root.itertext()) in ("", "&e;")


@pytest.mark.parametrize(
    "record, code",
    [
        (
            {
                "valve_id": "demo",
                "state": "OPEN",
                "colour": "green",
                "evidence_refs": [],
            },
            "VALVE_STATE_WITHOUT_EVIDENCE",
        ),
        (
            {"state": "CLOSED", "evidence_refs": ["ref"], "owner_accepted": False},
            "VALVE_STATE_NOT_OWNER_ACCEPTED",
        ),
        ({"state": "AJAR"}, "INVALID_VALVE_STATE"),
    ],
)
def test_operating_state_guard_rejects_unsupported_states(record, code):
    with pytest.raises(ValueError, match=code):
        ingress.assert_operating_state_evidence(record)


def test_operating_state_guard_accepts_unknown_and_evidenced_states():
    assert ingress.assert_operating_state_evidence({"state": "UNKNOWN"})
    assert ingress.assert_operating_state_evidence(
        {"state": "OPEN", "evidence_refs": ["r"], "owner_accepted": True}
    )


def test_layer_tree_report_flags_ordinary_group_nesting(synthetic_root):
    rows = {r["id"]: r for r in ingress.layer_tree_report(synthetic_root)}
    assert rows["annot_nested"]["via_ordinary_groups"] == 1
    assert rows["base_detail_on"]["via_ordinary_groups"] == 0


_ATTR_SVG = b"""<svg xmlns="http://www.w3.org/2000/svg"
 xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="10" height="10">
  <g inkscape:groupmode="layer" id="attr_hidden" inkscape:label="A" display="none"><rect width="1" height="1"/></g>
  <g inkscape:groupmode="layer" id="style_wins" inkscape:label="B" display="none" style="display:inline">
    <rect width="1" height="1"/></g>
  <g inkscape:groupmode="layer" id="style_hidden" inkscape:label="C" style="fill:red; display : none">
    <rect width="1" height="1"/></g>
</svg>"""


def test_layer_visibility_honours_display_presentation_attribute():
    """A layer hidden by the ``display`` attribute is not source-visible; a ``style`` declaration overrides it."""
    root = etree.fromstring(_ATTR_SVG)
    vis = {x["id"]: x["source_visible"] for x in ingress.layer_items(root)}
    assert vis == {"attr_hidden": False, "style_wins": True, "style_hidden": False}


def test_isolated_svg_clears_display_attribute_on_layers():
    root = etree.fromstring(_ATTR_SVG)
    _, runs = paint_runs.paint_atoms(root)
    run = next(r for r in runs if r["owner"] == "attr_hidden")
    out = etree.fromstring(paint_runs.isolated_svg(root, run))
    layer = next(e for e in out.iter() if e.get("id") == "attr_hidden")
    assert layer.get("display") is None
