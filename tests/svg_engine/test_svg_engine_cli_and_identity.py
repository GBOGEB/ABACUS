"""Command line exit codes, page identity, tag crosswalk and layer reconciliation."""

from __future__ import annotations

import csv
import json

import pytest

from tests.svg_engine.conftest import require

require("lxml", "fitz", "pptx")
import fitz  # noqa: E402

from DMAIC_V3.svg_engine import ingress, ooxml_inventory, page_identity  # noqa: E402
from DMAIC_V3.svg_engine.__main__ import main as cli  # noqa: E402

SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" '
    'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
    'width="100mm" height="50mm" viewBox="0 0 100 50">{}</svg>'
)
LAYER = '<g id="{0}" inkscape:groupmode="layer" inkscape:label="{0}">{1}</g>'


def text_svg(path, *words):
    body = "".join(
        f'<text x="5" y="{9 * i + 9}">{w}</text>' for i, w in enumerate(words)
    )
    path.write_text(SVG.format(body), encoding="utf-8")
    return path


def text_pdf(path, *pages):
    with fitz.open() as doc:
        for words in pages:
            doc.new_page(width=300, height=200).insert_text((20, 40), words)
        doc.save(path)
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_page_identity_matches_each_page_to_its_own_source(tmp_path):
    pdf = text_pdf(tmp_path / "a.pdf", "alpha bravo charlie", "delta echo stray")
    first = text_svg(tmp_path / "first.svg", "alpha", "bravo", "charlie")
    second = text_svg(tmp_path / "second.svg", "delta", "echo")

    # Candidates are given in the opposite order, so position cannot pass.
    res = page_identity.page_identity(pdf, [second, first])

    assert [p["best_match"] for p in res["pages"]] == ["first.svg", "second.svg"]
    assert res["authored_pdf_sha256"] == ingress.sha(pdf.read_bytes())
    page1, page2 = res["pages"]
    assert page1["size_pt"] == [300, 200]
    assert page1["scores"]["first.svg"]["page_recall"] == 1
    assert page1["scores"]["second.svg"]["shared_tokens"] == 0
    assert page1["top_unmatched_page_tokens"] == []
    assert page2["scores"]["second.svg"]["page_recall"] == pytest.approx(
        2 / 3, abs=1e-4
    )
    assert page2["scores"]["second.svg"]["svg_recall"] == 1
    assert len(page2["top_unmatched_page_tokens"]) == 1
    assert page2["top_unmatched_page_tokens"][0].lower() == "stray"


def test_page_identity_without_candidates_names_no_match(tmp_path):
    pdf = text_pdf(tmp_path / "a.pdf", "alpha")
    (page,) = page_identity.page_identity(pdf, [])["pages"]
    assert page["best_match"] is None
    assert page["top_unmatched_page_tokens"] == []


def test_page_identity_command_writes_the_same_result(tmp_path, capsys):
    pdf = text_pdf(tmp_path / "a.pdf", "alpha bravo")
    svg = text_svg(tmp_path / "s.svg", "alpha", "bravo")
    out = tmp_path / "identity.json"
    assert cli(["page-identity", str(pdf), str(out), str(svg)]) == 0
    assert read(out) == page_identity.page_identity(pdf, [svg])
    assert capsys.readouterr().out.split() == ["1", "s.svg"]


def test_fixture_and_geometry_commands(tmp_path, capsys):
    deck, out = tmp_path / "deck.pptx", tmp_path / "geometry.json"
    assert cli(["fixture", str(deck)]) == 0
    assert cli(["ooxml-geometry", str(deck), str(out)]) == 0
    assert len(read(out)["slides"]) == 2
    summary = capsys.readouterr().out.split("\n", 1)[1]
    assert "slides" not in json.loads(summary)


@pytest.mark.parametrize("result, code", [("PASS", 0), ("FAIL", 1)])
def test_ooxml_qa_exit_code_follows_the_receipt(result, code, tmp_path, monkeypatch):
    from DMAIC_V3.svg_engine import ooxml_qa

    seen = []

    def compare(adapter, oracle, tol):
        seen.append((adapter, oracle, tol))
        return {"result": result, "compared": 1, "failures": []}

    monkeypatch.setattr(ooxml_qa, "compare_with_oracle", compare)
    (tmp_path / "a.json").write_text('{"side": "adapter"}', encoding="utf-8")
    # PowerShell writes the oracle with a byte order mark.
    (tmp_path / "o.json").write_text('{"side": "oracle"}', encoding="utf-8-sig")
    args = [str(tmp_path / n) for n in ("a.json", "o.json", "out.json")]
    assert cli(["ooxml-qa", *args, "--tol-mm", "0.2"]) == code
    assert seen == [({"side": "adapter"}, {"side": "oracle"}, 0.2)]
    assert read(tmp_path / "out.json")["result"] == result


def test_tag_crosswalk_is_exact_after_removing_separators():
    root = ingress.parse_svg(
        SVG.format("<text>TT-101</text><text>cv 202</text><text>PT1011</text>").encode()
    )
    deck = {
        "slides": [
            {
                "number": 1,
                "text": "TT 101 and TT-101, CV202, PT 101",
                "shapes": [{"type": "pic"}, {"type": "sp"}],
            },
            {"number": 2, "text": "no tags", "shapes": []},
        ]
    }
    res = ooxml_inventory.tag_crosswalk(deck, root)
    first, second = res["crosswalk"]
    assert res["source_native_svg_unique_tags"] == 2
    assert first["tags_exactly_present_in_svg"] == ["CV202", "TT101"]
    assert first["tags_without_svg_text_match"] == ["PT101"]
    assert first["native_picture_count"] == 1
    assert second["review_text_tags"] == []
    assert res["review_deck_tag_tokens"] == 3


def test_reconcile_layers_reports_both_sides_and_keeps_the_source(tmp_path):
    root = ingress.parse_svg(
        SVG.format(LAYER.format("A", LAYER.format("B", "<rect/>"))).encode()
    )
    source, out = tmp_path / "layers.csv", tmp_path / "reconciled.csv"
    source.write_text("id,text_count\nA,7\nGONE,1\n", encoding="utf-8-sig")
    before = source.read_bytes()

    res = ooxml_inventory.reconcile_layers(ingress.layer_items(root), source, out)

    assert source.read_bytes() == before
    assert res["csv_only"] == ["GONE"]
    assert [x["id"] for x in res["missing_csv"]] == ["B"]
    assert (res["source_csv_count"], res["source_svg_layer_count"]) == (2, 2)
    with out.open(encoding="utf-8", newline="") as f:
        a, b = csv.DictReader(f)
    assert (a["evidence"], a["csv_text_count"]) == ("SVG_XML_AND_CSV", "7")
    assert (b["evidence"], b["source_parent_id"]) == ("SVG_XML_RECOVERED", "A")


def test_fidelity_exit_code_is_one_when_a_check_fails(tmp_path):
    require("numpy", "cairosvg")
    svg = tmp_path / "s.svg"
    svg.write_text(
        SVG.format(LAYER.format("A", '<rect width="20" height="20"/>')),
        encoding="utf-8",
    )
    pdf, receipt = tmp_path / "n.pdf", tmp_path / "receipt.json"
    assert cli(["nested-pdf", str(svg), str(pdf)]) == 0
    assert cli(["fidelity", str(svg), str(pdf), str(receipt)]) == 0
    assert read(receipt)["summary"]["FAIL"] == 0

    # Paint over the page: the drawing no longer matches its source.
    spoiled = tmp_path / "spoiled.pdf"
    with fitz.open(pdf) as doc:
        doc[0].draw_rect(doc[0].rect, color=(1, 0, 0), fill=(1, 0, 0))
        doc.save(spoiled)
    build = str(pdf.with_suffix(".build.json"))
    args = ["fidelity", str(svg), str(spoiled), str(receipt), "--build", build]
    assert cli(args) == 1
    assert read(receipt)["summary"]["FAIL"] > 0
