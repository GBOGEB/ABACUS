"""Drawing readers on small synthetic drawings: draw.io, Mermaid, SVG shapes and the PPTX shapes that are not plain boxes.

Expected values are worked out by hand from the drawing, not copied from the reader's output.
"""

from __future__ import annotations

import base64
import unittest
import urllib.parse
import zlib

from tests.binary_engines import _env


def _write(name: str, text: str):
    folder = _env.BASE / "drawing_formats"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, "utf-8")
    return path


def _by_id(items):
    return {i["id"]: i for i in items}


class _Reader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _env.require(*_env.DEPS)
        _env.require_kernels()
        cls.dg = _env.engine("deep_graph")


MODEL = """<mxGraphModel><root>
<mxCell id="0"/><mxCell id="1" parent="0"/>
<mxCell id="box" value="FRAME" style="swimlane;fillColor=#ffffff" vertex="1" parent="1">
  <mxGeometry x="100" y="50" width="200" height="200"/></mxCell>
<mxCell id="a" value="&lt;b&gt;PUMP&lt;/b&gt; P-101" style="ellipse;dashed=1;strokeColor=#ff0000" vertex="1" parent="box">
  <mxGeometry x="10" y="20" width="40" height="40"/></mxCell>
<mxCell id="b" value="TANK" style="shape=cylinder3" vertex="1" parent="1">
  <mxGeometry x="400" y="70" width="40" height="40"/></mxCell>
<mxCell id="e1" value="feed" style="strokeColor=#00ff00;dashed=1" edge="1" parent="1" source="a" target="b">
  <mxGeometry relative="1"/></mxCell>
<mxCell id="e2" style="startArrow=classic;endArrow=none" edge="1" parent="1" source="a" target="b">
  <mxGeometry relative="1"/></mxCell>
<mxCell id="e3" style="endArrow=none" edge="1" parent="1">
  <mxGeometry relative="1"><mxPoint x="1000" y="900" as="sourcePoint"/><mxPoint x="1200" y="900" as="targetPoint"/>
  </mxGeometry></mxCell>
</root></mxGraphModel>"""


@_env.gated(*_env.DEPS, kernels=True)
class Drawio(_Reader):
    def read(self, name, text):
        return self.dg.read_drawio(_write(name, text))

    def test_child_position_adds_its_container(self):
        nodes = _by_id(self.read("plain.drawio", MODEL)["nodes"])
        self.assertEqual(nodes["p1:a"]["bbox"], [110.0, 70.0, 40.0, 40.0])

    def test_text_kind_and_style(self):
        nodes = _by_id(self.read("plain.drawio", MODEL)["nodes"])
        a, b = nodes["p1:a"], nodes["p1:b"]
        self.assertEqual(
            (a["text"], a["kind"], a["dash"]), ("PUMP P-101", "ellipse", "dash")
        )
        self.assertEqual(
            (a["line"], b["fill"], b["dash"]), ("#ff0000", "default", "solid")
        )
        self.assertEqual(
            (nodes["p1:box"]["kind"], b["kind"]), ("swimlane", "cylinder3")
        )

    def test_edge_ends_and_directions(self):
        edges = _by_id(self.read("plain.drawio", MODEL)["edges"])
        e1, e2, e3 = (edges[f"p1:e{i}"] for i in (1, 2, 3))
        self.assertEqual((e1["src"], e1["dst"], e1["how"]), ("p1:a", "p1:b", "bound"))
        self.assertEqual(
            [e["direction"] for e in (e1, e2, e3)], ["forward", "backward", "none"]
        )
        self.assertEqual((e1["label"], e1["dash"]), ("feed", "dash"))

    def test_attached_edge_runs_between_shape_centres(self):
        e = _by_id(self.read("plain.drawio", MODEL)["edges"])["p1:e1"]
        self.assertEqual((e["p0"], e["p1"]), ((130.0, 90.0), (420.0, 90.0)))

    def test_free_edge_is_not_bound(self):
        e = _by_id(self.read("plain.drawio", MODEL)["edges"])["p1:e3"]
        self.assertNotEqual(e["how"], "bound")
        self.assertNotEqual(e["evidence"], "FILE_CONNECTED")

    def test_compressed_diagram_reads_the_same(self):
        packer = zlib.compressobj(9, zlib.DEFLATED, -15)
        raw = packer.compress(urllib.parse.quote(MODEL).encode()) + packer.flush()
        text = base64.b64encode(raw).decode()
        packed = self.read(
            "packed.drawio",
            f'<mxfile><diagram name="Loop">{text}</diagram></mxfile>',
        )
        plain = self.read("plain.drawio", MODEL)
        self.assertEqual(packed["pages"][0]["name"], "Loop")
        for kind in ("nodes", "edges"):
            self.assertEqual(len(plain[kind]), 3)
            self.assertEqual(
                [(i["id"], i.get("bbox"), i.get("how")) for i in packed[kind]],
                [(i["id"], i.get("bbox"), i.get("how")) for i in plain[kind]],
            )


@_env.gated(*_env.DEPS, kernels=True)
class Mermaid(_Reader):
    def test_labels_directions_and_dashes(self):
        g = self.dg.read_mermaid(
            _write(
                "loop.mmd",
                "graph LR\n"
                '  A["Pump P-101"] -->|feed| B\n'
                "  B -.-> C\n"
                "  C <--> D\n"
                "  D --- A\n",
            )
        )
        self.assertEqual(
            {n["id"]: n["text"] for n in g["nodes"]},
            {"p1:A": "Pump P-101", "p1:B": "B", "p1:C": "C", "p1:D": "D"},
        )
        self.assertEqual(
            [(e["src"], e["dst"], e["direction"], e["dash"]) for e in g["edges"]],
            [
                ("p1:A", "p1:B", "forward", "solid"),
                ("p1:B", "p1:C", "forward", "dash"),
                ("p1:C", "p1:D", "both", "solid"),
                ("p1:D", "p1:A", "none", "solid"),
            ],
        )
        self.assertEqual(g["edges"][0]["label"], "feed")

    def edges(self, *lines):
        g = self.dg.read_mermaid(_write("edges.mmd", "graph LR\n" + "\n".join(lines)))
        return [(e["src"][3:], e["dst"][3:]) for e in g["edges"]]

    def test_every_link_of_a_chain_is_read(self):
        self.assertEqual(self.edges("A --> B --> C"), [("A", "B"), ("B", "C")])
        self.assertEqual(self.edges("A-->B-->C"), [("A", "B"), ("B", "C")])

    def test_label_words_are_never_nodes(self):
        for shape in (
            '["hot gas"]',
            "[hot gas]",
            "(hot gas)",
            "{hot gas}",
            "((hot gas))",
        ):
            with self.subTest(shape):
                self.assertEqual(
                    self.edges(f"A{shape} --> B{shape} --> C"), [("A", "B"), ("B", "C")]
                )

    def test_hyphenated_ids_survive(self):
        self.assertEqual(
            self.edges("feed-line --> cold-box"), [("feed-line", "cold-box")]
        )


@_env.gated(*_env.DEPS, kernels=True)
class SvgPaths(_Reader):
    def test_absolute_and_relative_commands_reach_the_same_points(self):
        want = [(1.0, 1.0), (4.0, 1.0), (4.0, 5.0), (6.0, 7.0)]
        for d in ("M1 1 H4 V5 L6 7", "m1 1 h3 v4 l2 2"):
            with self.subTest(d):
                self.assertEqual(self.dg._path_points(d), (want, False))

    def test_curve_ends_at_its_last_pair_and_z_closes(self):
        pts, closed = self.dg._path_points("M0 0 C1 1 2 2 3 0 Z")
        self.assertEqual((pts, closed), ([(0.0, 0.0), (3.0, 0.0), (0.0, 0.0)], True))

    def test_extra_pairs_after_a_move_are_lines(self):
        self.assertEqual(
            self.dg._path_points("M0 0 2 0 2 2")[0],
            [(0.0, 0.0), (2.0, 0.0), (2.0, 2.0)],
        )

    def test_truncated_or_empty_path_stops(self):
        self.assertEqual(self.dg._path_points("M0 0 L5"), ([(0.0, 0.0)], False))
        self.assertEqual(self.dg._path_points(None), ([], False))
        self.assertEqual(self.dg._path_points("3 4"), ([], False))


SVG = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 400 200">
<style>.cold, .chilled {fill: #0000ff; stroke: #000088}</style>
<defs><rect id="hidden" width="9" height="9"/></defs>
<g id="skid" transform="translate(100 50)">
  <rect id="pump" class="cold" x="10" y="10" width="40" height="20"/>
  <circle id="valve" cx="100" cy="20" r="10" style="fill: #ff0000"/>
  <polygon id="tri" points="150,10 170,10 160,30"/>
</g>
<image id="photo" x="0" y="0" width="50" height="40"/>
<use id="again" xlink:href="#pump"/>
</svg>"""


@_env.gated(*_env.DEPS, kernels=True)
class Svg(_Reader):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.g = cls.dg.read_svg(_write("skid.svg", SVG))
        cls.nodes = {i.split(":", 1)[1]: n for i, n in _by_id(cls.g["nodes"]).items()}

    def test_group_offset_is_applied(self):
        self.assertEqual(list(self.nodes["pump"]["bbox"]), [110.0, 60.0, 40.0, 20.0])
        self.assertEqual(list(self.nodes["valve"]["bbox"]), [190.0, 60.0, 20.0, 20.0])
        self.assertEqual(list(self.nodes["tri"]["bbox"]), [250.0, 60.0, 20.0, 20.0])

    def test_class_and_inline_styles(self):
        self.assertEqual(self.nodes["pump"]["fill"], "#0000ff")
        self.assertEqual(self.nodes["valve"]["fill"], "#ff0000")

    def test_definitions_are_not_drawn_and_use_is_reported(self):
        self.assertNotIn("hidden", self.nodes)
        self.assertTrue(any("<use> #pump not expanded" in n for n in self.g["notes"]))

    def test_raster_is_marked_as_raster(self):
        self.assertEqual(self.nodes["photo"]["kind"], "raster_image")


@_env.gated(*_env.DEPS, kernels=True)
class PptxShapes(_Reader):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Emu

        pres = Presentation()
        slide = pres.slides.add_slide(pres.slide_layouts[6])

        def box(shapes, kind, x, y, name):
            s = shapes.add_shape(kind, Emu(x), Emu(y), Emu(1000), Emu(500))
            s.name = name
            return s

        group = slide.shapes.add_group_shape()
        cls.ids = {"in_group": box(group.shapes, 1, 2000, 3000, "in").shape_id}
        # python-pptx sizes the group to its child; doubling its extent scales the child on the slide
        group.width, group.height = Emu(2000), Emu(1000)
        for name, kind, y in (
            ("right", MSO_SHAPE.RIGHT_ARROW, 100000),
            ("left", MSO_SHAPE.LEFT_ARROW, 200000),
            ("down", MSO_SHAPE.DOWN_ARROW, 300000),
            ("both", MSO_SHAPE.LEFT_RIGHT_ARROW, 400000),
        ):
            cls.ids[name] = box(slide.shapes, kind, 5000, y, name).shape_id
        table = slide.shapes.add_table(
            2, 2, Emu(1000), Emu(500000), Emu(4000), Emu(2000)
        )
        cls.ids["table"] = table.shape_id
        path = _env.BASE / "drawing_formats" / "shapes.pptx"
        path.parent.mkdir(parents=True, exist_ok=True)
        pres.save(path)
        g = cls.dg.read_pptx(path)
        cls.nodes, cls.edges = _by_id(g["nodes"]), _by_id(g["edges"])

    def test_child_is_scaled_with_its_group(self):
        n = self.nodes[f"s1:{self.ids['in_group']}"]
        self.assertEqual([round(v) for v in n["bbox"]], [2000, 3000, 2000, 1000])
        self.assertEqual(self.nodes[n["group"]]["kind"], "group")

    def test_block_arrows_are_edges_with_the_drawn_direction(self):
        ends = {
            k: (e["p0"], e["p1"], e["direction"])
            for k in ("right", "left", "down", "both")
            for e in [self.edges[f"s1:{self.ids[k]}"]]
        }
        self.assertEqual(ends["right"], ((5000, 100250), (6000, 100250), "forward"))
        self.assertEqual(ends["left"], ((6000, 200250), (5000, 200250), "forward"))
        self.assertEqual(ends["down"], ((5500, 300000), (5500, 300500), "forward"))
        self.assertEqual(ends["both"], ((5000, 400250), (6000, 400250), "both"))

    def test_table_frame_is_a_table(self):
        n = self.nodes[f"s1:{self.ids['table']}"]
        self.assertEqual(n["kind"], "table")
        self.assertEqual([round(v) for v in n["bbox"]][:2], [1000, 500000])


class Redraw(_Reader):
    """The page is 600 wide, so one drawing unit is 2 units in the 1200-wide redraw."""

    def page(self, name, **page):
        box = {"id": "a", "page": "p", "kind": "box", "bbox": [110, 70, 50, 20]}
        edge = {"page": "p", "p0": (110, 70), "p1": (160, 120), "how": "bound"}
        graph = {
            "pages": [{"id": "p", "w": 600, "h": 300, "x0": 10, "y0": 20, **page}],
            "nodes": [{**box, "text": "P & T", "fill": "#ffffff"}],
            "edges": [{**edge, "direction": "backward", "dash": "dash"}],
        }
        out = _write(name, "")
        self.assertEqual(self.dg.redraw(graph, "p", out), out)
        return out.read_text("utf-8")

    def test_page_with_y_down(self):
        svg = self.page("down.svg")
        # x: (110 - 10) * 2; y: (70 - 20) * 2
        self.assertIn('<rect x="200.0" y="100.0" width="100.0" height="40.0"', svg)
        # A backward edge is drawn from its second point to its first.
        self.assertIn('x1="300.0" y1="200.0" x2="200.0" y2="100.0"', svg)
        self.assertIn('stroke-dasharray="4 3" marker-end="url(#a)"', svg)
        self.assertIn("P &amp; T", svg)

    def test_page_with_y_up(self):
        svg = self.page("up.svg", y_up=True)
        # The top of the box is at 90: (300 - (90 - 20)) * 2
        self.assertIn('<rect x="200.0" y="460.0" width="100.0" height="40.0"', svg)
        self.assertIn('x1="300.0" y1="400.0" x2="200.0" y2="500.0"', svg)

    def test_unknown_or_unsized_page_is_not_drawn(self):
        out = _env.BASE / "drawing_formats" / "none.svg"
        graph = {"pages": [{"id": "p", "w": 0, "h": 0}], "nodes": [], "edges": []}
        self.assertIsNone(self.dg.redraw(graph, "p", out))
        self.assertIsNone(self.dg.redraw(graph, "other", out))
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
