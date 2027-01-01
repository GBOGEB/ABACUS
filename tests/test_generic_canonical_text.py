"""The public copies of contract-derived texts are generic, and the check notices when one is not."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "generic_canonical_text", ROOT / "scripts" / "generic_canonical_text.py"
)
twin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(twin)

TRACKED = [*twin.FILES, *twin.COPIES, twin.GENERATOR, twin.RTM_JSON, twin.RTM_PAGE]
TRACKED.append(twin.AUDIT)


@pytest.fixture
def tree(tmp_path):
    for name in TRACKED:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, tmp_path / name)
    return tmp_path


def edit(tree, name, old, new):
    text = (tree / name).read_text(encoding="utf-8")
    assert old in text
    (tree / name).write_text(text.replace(old, new, 1), encoding="utf-8")
    return "\n".join(twin.problems(tree))


def test_tracked_files_are_generic(capsys):
    assert twin.main(["--check"]) == 0
    assert "PASS" in capsys.readouterr().out


def test_real_word_in_html_json_or_markdown_is_found(tree):
    page = f"{twin.CANONICAL}/MASTER_Input_full.html"
    assert page in edit(tree, page, "</p>", " zebrafinch</p>")
    assert twin.REQUIREMENTS in edit(
        tree, twin.REQUIREMENTS, '"text": "', '"text": "zebrafinch '
    )
    markdown = "qplant/canonical_master/MASTER_Input_full.md"
    assert markdown in edit(tree, markdown, "\n", "\nThe pump runs at 73519 rpm\n")


def test_real_word_in_a_generator_record_is_found(tree):
    first = twin.rtm_literals((tree / twin.GENERATOR).read_text(encoding="utf-8"))[0]
    text = first["description"].value
    found = edit(tree, twin.GENERATOR, text, f"{text} zebrafinch")
    assert twin.GENERATOR in found and twin.RTM_JSON in found


def test_changed_copy_audit_quote_and_missing_file_are_found(tree):
    copy = "qplant/canonical_master/slices/heat_loads.html"
    assert f"{copy}: differs" in edit(tree, copy, "</p>", "</p>\n")
    assert twin.AUDIT in edit(tree, twin.AUDIT, twin.AUDIT_NOTE, "quoted words")
    (tree / twin.FILES[0]).unlink()
    assert "missing" in "\n".join(twin.problems(tree))


def test_page_heading_must_belong_to_the_generator(tree):
    page = (tree / twin.RTM_PAGE).read_text(encoding="utf-8")
    line = next(x for x in page.split("\n") if x.startswith("**Description:**"))
    found = edit(tree, twin.RTM_PAGE, line, "**Description:** zebrafinch")
    assert f"{twin.RTM_PAGE}: a description" in found


def test_requirement_records_keep_their_structure():
    rows = json.loads((ROOT / twin.REQUIREMENTS).read_text(encoding="utf-8"))
    assert len(rows) == 1254
    assert len({row["id"] for row in rows}) == len(rows)
    assert {row["type"] for row in rows} == {"mandatory", "reference"}


def test_page_twin_keeps_tags_links_and_drops_loose_text():
    source = (
        "<html><title>Real name</title><style>p{color:red}</style><!-- secret -->"
        '<h1>Real name</h1><a href="#sec-1" title="Real">1.2 Pump</a>'
        "<p>REQ-001 The pump shall run at 5 bar &amp; stop</p></html>"
    )
    out = twin.Twinner().page(source)
    assert out.count(twin.MARKER) == 2
    assert 'href="#sec-1"' in out and "p{color:red}" in out
    assert "REQ-001" in out and "shall" in out and ">1.2 " in out
    assert not twin.foreign_words("a.html", out)
    for real in ("Real", "ump", "secret", "5", "stop"):
        assert real not in out


def test_equal_text_gets_equal_twin():
    twinner = twin.Twinner()
    assert twinner.text("cold box one") == twinner.text("cold box one")


def test_twins_can_be_rebuilt_and_a_stale_tree_is_reported(tree, tmp_path, capsys):
    originals = tmp_path / "originals"
    for name in TRACKED:
        (originals / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, originals / name)
    dry = ["--from", str(originals), "--root", str(tree)]
    assert twin.main(dry) == 1
    assert "STALE" in capsys.readouterr().out
    assert twin.main([*dry, "--write"]) == 0
    assert twin.main(dry) == 0
    assert "CURRENT" in capsys.readouterr().out


def test_a_regenerated_report_says_that_its_text_is_synthetic(tmp_path):
    spec = importlib.util.spec_from_file_location("rtm_gen", ROOT / twin.GENERATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    report = tmp_path / "report.md"
    generator = module.ImprovedCryoplantRTMGenerator()
    generator.create_markdown_document([], str(report))
    text = report.read_text(encoding="utf-8")
    assert f"{twin.MARKER}." in text
    assert "must not be used for engineering" in text
    assert not any(claim in text for claim in twin.REPORT_CLAIMS)


def test_a_report_without_the_label_is_found(tree):
    found = edit(tree, twin.GENERATOR, f"\n{twin.MARKER}.\n", "\n")
    assert f"{twin.GENERATOR}: the report does not say" in found


def test_an_unknown_report_is_refused():
    with pytest.raises(twin.TwinError):
        twin.relabel("another report")
