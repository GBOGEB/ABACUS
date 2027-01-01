"""Slide relationships and slide identity in slide_atlas (BE-W26-C), end to end through the real pipeline.

estate_inventory -> estate_probe -> estate_scaffold -> slide_atlas, decks written into the example MI root,
exactly as test_binary_engines_drawings.py does. Synthetic decks only.

P00 control: a byte copy of a deck is EXACT_COPY
P01 (PPTX-01) a slide referenced by an absolute OPC target (/ppt/slides/slide1.xml) is read, not silently dropped
P02 (PPTX-02) same text, layout and colours but a different picture is not called EXACT_COPY
P03 (PPTX-03) a colour-only restyle stays a distinct version in its family
"""

from __future__ import annotations

import io
import json
import shutil
import unittest
import zipfile

from tests.binary_engines import _env, _fixtures

WORDS = (
    "the feed line carries cold gas from the storage tank to the pump skid and back through the return "
    "header while the bypass valve stays closed during normal operation of the loop"
)


def _png(rgb):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), rgb).save(buf, "PNG")
    buf.seek(0)
    return buf


def _deck(path, picture=None, colour=None):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches

    _fixtures.build_deck(path, "loop A", WORDS)
    if picture is None and colour is None:
        return
    pres = Presentation(path)
    slide = pres.slides[0]
    if picture is not None:
        slide.shapes.add_picture(
            _png(picture), Inches(7), Inches(1), Inches(1), Inches(1)
        )
    if colour is not None:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for p in shape.text_frame.paragraphs:
                    for r in p.runs:
                        r.font.color.rgb = RGBColor.from_string(colour)
    pres.save(path)


def _absolute_target(path):
    """Rewrite the presentation's slide relationship to the absolute form; valid OPC, same slide."""
    with zipfile.ZipFile(path) as zf:
        members = {i.filename: zf.read(i.filename) for i in zf.infolist()}
    rels = members["ppt/_rels/presentation.xml.rels"].decode()
    assert 'Target="slides/slide1.xml"' in rels
    members["ppt/_rels/presentation.xml.rels"] = rels.replace(
        'Target="slides/slide1.xml"', 'Target="/ppt/slides/slide1.xml"'
    ).encode()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for n, b in members.items():
            zf.writestr(n, b)


@_env.gated(*_env.DEPS, kernels=True)
class PptxFindings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _env.require(*_env.DEPS)
        _env.require_kernels()
        root = _env.BASE
        cls.names = {
            "base": "w26_pic_red.pptx",
            "copy": "w26_pic_red_copy.pptx",
            "pic": "w26_pic_blue.pptx",
            "col": "w26_colour_purple.pptx",
            "abs": "w26_absolute_target.pptx",
        }
        _deck(root / cls.names["base"], picture=(200, 0, 0))
        shutil.copy(root / cls.names["base"], root / cls.names["copy"])
        _deck(root / cls.names["pic"], picture=(0, 0, 200))
        _deck(root / cls.names["col"], picture=(200, 0, 0), colour="984A9C")
        _deck(root / cls.names["abs"], picture=(200, 0, 0))
        _absolute_target(root / cls.names["abs"])
        cls.steps = [
            _env.run_main("estate_inventory", "--root-id", "MI"),
            _env.run_main("estate_probe", "--root-id", "MI", "--types", "PPTX"),
            _env.run_main("estate_scaffold"),
            _env.run_main("slide_atlas"),
        ]
        cls.atlas = json.loads(
            (_env.HOME / "deep" / "slide_atlas.json").read_text("utf-8")
        )
        cls.deck_of = {}
        for s in cls.atlas["slides"]:
            cls.deck_of.setdefault(s["deck"].split(":", 1)[1], []).append(s)

    def _slide(self, key):
        ss = self.deck_of.get(self.names[key], [])
        self.assertEqual(len(ss), 1, f"{self.names[key]}: {len(ss)} slides read")
        return ss[0]

    def _pair(self, k1, k2):
        a, b = self.atlas["slides"].index(self._slide(k1)), self.atlas["slides"].index(
            self._slide(k2)
        )
        return next(
            (p for p in self.atlas["pairs"] if {p["a"], p["b"]} == {a, b}), None
        )

    def test_steps_pass(self):
        for code, out in self.steps:
            self.assertEqual(code, 0, out[-2000:])

    def test_p00_byte_copy_is_exact(self):
        self.assertEqual(self._pair("base", "copy")["kind"], "EXACT_COPY")

    def test_p01_absolute_slide_target_read(self):
        deck = next(
            v for k, v in self.atlas["decks"].items() if k.endswith(self.names["abs"])
        )
        self.assertEqual(
            deck.get("slides"), 1, "a valid slide was dropped without a word"
        )

    def test_p02_different_picture_not_exact(self):
        p = self._pair("base", "pic")
        self.assertIsNotNone(p)
        self.assertNotEqual(
            p["kind"],
            "EXACT_COPY",
            "slides with different pictures were called exact copies",
        )

    def test_p03_colour_restyle_is_a_version(self):
        a, b = self.atlas["slides"].index(self._slide("base")), self.atlas[
            "slides"
        ].index(self._slide("col"))
        fam = next(
            f for f in self.atlas["families"] if a in f["members"] and b in f["members"]
        )
        vers = set(fam["versions"])
        self.assertGreaterEqual(
            len(vers),
            2,
            f"colour-only restyle collapsed into one version: {fam['versions']}",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
