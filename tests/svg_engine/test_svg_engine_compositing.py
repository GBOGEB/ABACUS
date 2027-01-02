"""Clones across layers and shared opacity survive the split into paint runs."""

from __future__ import annotations

import pytest

from tests.svg_engine.conftest import require

require("lxml", "numpy", "fitz", "cairosvg")
from lxml import etree  # noqa: E402

from DMAIC_V3.svg_engine import fidelity, ingress, paint_runs, pdf_ocg  # noqa: E402

HEAD = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
    'width="100mm" height="100mm" viewBox="0 0 100 100">'
)


def layer(lid, body, attrs=""):
    return (
        f'<g id="{lid}" inkscape:groupmode="layer" inkscape:label="{lid}" {attrs}>'
        f"{body}</g>"
    )


def rect(x, y, size=50, rid="", fill="#000"):
    return (
        f'<rect {rid and f"id={rid!r}"} x="{x}" y="{y}" width="{size}" '
        f'height="{size}" fill="{fill}"/>'
    )


def parse(body):
    return ingress.parse_svg((HEAD + body + "</svg>").encode())


CASES = {
    "clone_in_nested_layer": layer(
        "P", rect(5, 5, 20, "r", "#f00") + layer("K", '<use xlink:href="#r" x="50"/>')
    ),
    "clone_in_sibling_layer": layer("A", rect(5, 5, 20, "r", "#f00"))
    + layer("B", '<use href="#r" x="50" y="50"/>'),
    "clone_of_clone_in_group": layer(
        "A", f'<g id="grp">{rect(5, 5, 20, "r", "#f00")}</g>'
    )
    + layer("B", '<use id="u" href="#grp" x="30"/>')
    + layer("C", '<use href="#u" y="40"/><use href="#r" y="70"/>'),
    "gradient_in_another_layers_defs": layer(
        "A",
        '<defs><linearGradient id="g"><stop offset="0" stop-color="#f00"/>'
        '<stop offset="1" stop-color="#00f"/></linearGradient></defs>'
        + rect(5, 5, 20, "r", "#0f0"),
    )
    + layer("B", rect(40, 40, 50, "", "url(#g)")),
    "stylesheet_at_the_root": "<style>.c{fill:#f00}</style>"
    + layer("A", '<rect class="c" width="40" height="40"/>')
    + layer("B", '<rect class="c" x="50" width="40" height="40"/>'),
    "stylesheet_in_another_layer": layer(
        "A", "<style>.c{fill:#f00}</style>" + rect(5, 5, 20)
    )
    + layer("B", '<rect class="c" x="50" width="40" height="40"/>'),
    "stylesheet_paints_with_another_layers_gradient": "<style>.c{fill:url(#g)}</style>"
    + layer(
        "A",
        '<defs><linearGradient id="g"><stop offset="0" stop-color="#f00"/>'
        '<stop offset="1" stop-color="#00f"/></linearGradient></defs>' + rect(5, 5, 20),
    )
    + layer("B", '<rect class="c" x="40" y="40" width="50" height="50"/>'),
    "position_rule_that_survives_the_split": "<style>rect + rect{fill:#f00}</style>"
    + layer("A", rect(0, 0, 20) + '<rect x="30" width="20" height="20"/>')
    + layer("B", rect(0, 50, 20) + '<rect x="30" y="50" width="20" height="20"/>'),
    "layer_opacity": layer("P", rect(5, 5) + layer("K", rect(30, 30)), 'opacity="0.5"'),
    "layer_opacity_in_style": layer(
        "P", rect(5, 5) + layer("K", rect(30, 30)), 'style="opacity:0.5;fill:#000"'
    ),
    "ordinary_group_opacity": layer(
        "P",
        rect(0, 0, 40, "", "#00f")
        + f'<g opacity="0.5">{rect(5, 5)}{layer("K", rect(30, 30))}</g>',
    ),
    "nested_opacity": layer(
        "P",
        rect(5, 5, 60)
        + layer(
            "K",
            rect(20, 20, 60, "", "#f00") + layer("L", rect(35, 35, 60, "", "#00f")),
            'opacity="0.5"',
        ),
        'opacity="0.6"',
    ),
    "hidden_child_in_opacity_group": layer(
        "P",
        rect(5, 5) + layer("K", rect(30, 30), 'style="display:none"') + rect(20, 45),
        'opacity="0.5"',
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_pdf_matches_the_source_in_every_layer_state(name, tmp_path):
    root = parse(CASES[name])
    built = pdf_ocg.build_nested_ocg_pdf(root, tmp_path / "n.pdf")
    pdf_ocg.build_flat_ocg_pdf(root, tmp_path / "f.pdf")
    receipt = fidelity.check_pdf_fidelity(
        tmp_path / "n.pdf", built, root, baseline_pdf=tmp_path / "f.pdf"
    )
    assert [c for c in receipt["checks"] if c["result"] == "FAIL"] == []


def test_opacity_preset_page_matches_the_source(tmp_path):
    root = parse(CASES["nested_opacity"])
    presets = {1: {}, 2: {"skip_subtrees": ["L"], "force_on": ["P"]}}
    built = pdf_ocg.build_nested_ocg_pdf(root, tmp_path / "n.pdf", page_presets=presets)
    receipt = fidelity.check_pdf_fidelity(tmp_path / "n.pdf", built, root)
    assert receipt["summary"]["FAIL"] == 0


TWO = [rect(0, 0, 30, "a"), '<rect class="c" x="50" width="30" height="30"/>']


@pytest.mark.parametrize(
    "css, second",
    [
        ("#A + #B rect{fill:red}", TWO[1]),
        ("#A ~ #B .c{fill:red}", TWO[1]),
        ("g:nth-of-type(2) rect{fill:red}", TWO[1]),
        # The isolated run starts to match a rule that the source does not.
        ("g:only-of-type rect{fill:red}", TWO[1]),
        # A clone's content moves to ``defs`` and leaves its ancestor behind.
        ("#A rect{fill:red}", '<use href="#a" x="50"/>'),
        # Isolation shows hidden layers by changing their style.
        ('g[style="display:none"] rect{fill:red}', TWO[1]),
    ],
)
def test_rules_that_match_differently_after_the_split_are_refused(
    css, second, tmp_path
):
    hidden = 'style="display:none"' if "display" in css else ""
    body = f"<style>{css}</style>" + layer("A", TWO[0]) + layer("B", second, hidden)
    for build in (pdf_ocg.build_nested_ocg_pdf, pdf_ocg.build_flat_ocg_pdf):
        with pytest.raises(ValueError, match="UNSPLITTABLE_STYLESHEET"):
            build(parse(body), tmp_path / "x.pdf")
        assert not (tmp_path / "x.pdf").exists()


def test_isolated_runs_carry_the_stylesheets_in_source_order():
    root = parse(
        "<style>.c{fill:#f00}</style>"
        + layer("A", rect(5, 5))
        + layer(
            "B", '<style>.c{fill:#00f}</style><rect class="c" width="9" height="9"/>'
        )
    )
    atoms, runs = paint_runs.paint_atoms(root)
    assert [r["owner"] for r in runs] == ["A", "B"] and len(atoms) == 2
    for run in runs:
        out = etree.fromstring(paint_runs.isolated_svg(root, run))
        assert [e.text for e in out.iter("{*}style")] == [
            ".c{fill:#f00}",
            ".c{fill:#00f}",
        ]


@pytest.mark.parametrize(
    "body, error",
    [
        (
            layer("A", layer("K", rect(5, 5))) + layer("B", '<use href="#A" x="9"/>'),
            "REFERENCE_TO_LAYER:A",
        ),
        (
            '<defs><mask id="m"><rect width="99" height="99" fill="#888"/></mask></defs>'
            + layer("P", rect(5, 5) + layer("K", rect(30, 30)), 'mask="url(#m)"'),
            "UNSPLITTABLE_COMPOSITING:mask:P",
        ),
        (
            "<defs><style>.half{opacity:0.5}</style></defs>"
            + layer("P", rect(5, 5) + layer("K", rect(30, 30)), 'class="half"'),
            "UNSPLITTABLE_COMPOSITING:stylesheet:P",
        ),
    ],
)
def test_what_cannot_be_split_faithfully_is_refused(body, error, tmp_path):
    for build in (pdf_ocg.build_nested_ocg_pdf, pdf_ocg.build_flat_ocg_pdf):
        with pytest.raises(ValueError, match=error):
            build(parse(body), tmp_path / "x.pdf")
        assert not (tmp_path / "x.pdf").exists()


def test_leaf_opacity_and_unrelated_stylesheets_are_still_accepted(tmp_path):
    root = parse(
        "<defs><style>.half{opacity:0.5} .p{fill-opacity:1}</style></defs>"
        + layer(
            "P",
            '<rect class="half" x="5" y="5" width="50" height="50"/>'
            + layer("K", rect(30, 30)),
            'class="p"',
        )
    )
    built = pdf_ocg.build_nested_ocg_pdf(root, tmp_path / "n.pdf")
    receipt = fidelity.check_pdf_fidelity(tmp_path / "n.pdf", built, root)
    assert receipt["summary"]["FAIL"] == 0
