"""Synthetic VSDX and XLSX packages for the reader regression tests. Nothing here comes from a real file.

Every package is a ``{part name: XML}`` mapping, so a test can see and change exactly what it reads. ``write`` uses
fixed member order and timestamps, which keeps the bytes the same on every run.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

DATE = (2026, 11, 29, 0, 0, 0)
V = "http://schemas.microsoft.com/office/visio/2012/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
WS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
CT = (
    '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/></Types>'
)


def write(path: Path, members: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, members[name])
    return path


def cells(**kv):
    return "".join(f'<Cell N="{k}" V="{v}"/>' for k, v in kv.items())


def box(i, x, y, w=1, h=1, text="", master=None, extra="", children=""):
    m = f' Master="{master}"' if master else ""
    c = (
        cells(PinX=x, PinY=y, Width=w, Height=h, LocPinX=w / 2, LocPinY=h / 2)
        if w is not None
        else cells(PinX=x, PinY=y)
    )
    t = f"<Text>{text}</Text>" if text else ""
    return f'<Shape ID="{i}" Type="Shape"{m}>{c}{extra}{t}{children}</Shape>'


def conn(i, bx, by, ex, ey, text=""):
    t = f"<Text>{text}</Text>" if text else ""
    return f'<Shape ID="{i}" Type="Shape">{cells(BeginX=bx, BeginY=by, EndX=ex, EndY=ey, EndArrow=1)}{t}</Shape>'


def page(shapes, connects=()):
    cs = "".join(
        f'<Connect FromSheet="{a}" FromCell="{b}" ToSheet="{c}"/>'
        for a, b, c in connects
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><PageContents xmlns="{V}"><Shapes>{"".join(shapes)}</Shapes>'
        f'{"<Connects>" + cs + "</Connects>" if cs else ""}</PageContents>'
    )


def base(pages, pages_xml=None, rels=None, masters=None):
    m = {"[Content_Types].xml": CT}
    m.update({f"visio/pages/page{k}.xml": v for k, v in pages.items()})
    if pages_xml:
        m["visio/pages/pages.xml"] = pages_xml
    if rels:
        m["visio/pages/_rels/pages.xml.rels"] = rels
    if masters:
        m["visio/masters/masters.xml"] = masters
    return m


# Two shapes A (1,1) and B (5,1), 1x1 inch; the connector runs between their facing borders.
A, B = box(1, 1, 1, text="A"), box(2, 5, 1, text="B")
VSDX = {
    # V01: both ends natively glued: BeginX->A, EndX->B.
    "v01_bound_two_node.vsdx": base(
        {1: page([A, B, conn(3, 1.5, 1, 4.5, 1)], [(3, "BeginX", 1), (3, "EndX", 2)])}
    ),
    # V02: BeginX->A plus an unsupported cell (a control handle) that names B. The far end is
    # left in open space, so no geometric snap can reach B either.
    "v02_unsupported_fromcell.vsdx": base(
        {
            1: page(
                [A, B, conn(3, 1.5, 1, 3.0, 4.0)],
                [(3, "BeginX", 1), (3, "Controls.Row_1", 2)],
            )
        }
    ),
    # V03: EndX is glued to sheet 99, which does not exist on the page. Far end in open space.
    "v03_dangling_tosheet.vsdx": base(
        {
            1: page(
                [A, B, conn(3, 1.5, 1, 3.0, 4.0)], [(3, "BeginX", 1), (3, "EndX", 99)]
            )
        }
    ),
    # V04: page files 1 and 3 (2 deleted); pages.xml lists Alpha then Gamma, bound through rels.
    "v04_nonconsecutive_pages.vsdx": base(
        {1: page([A]), 3: page([B])},
        pages_xml=(
            f'<?xml version="1.0" encoding="UTF-8"?><Pages xmlns="{V}" xmlns:r="{R}">'
            f'<Page ID="0" NameU="Alpha"><Rel r:id="rId1"/></Page>'
            f'<Page ID="5" NameU="Gamma"><Rel r:id="rId3"/></Page></Pages>'
        ),
        rels=(
            f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PR}">'
            f'<Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/page" Target="page1.xml"/>'
            f'<Relationship Id="rId3" Type="http://schemas.microsoft.com/visio/2010/relationships/page" Target="page3.xml"/>'
            f"</Relationships>"
        ),
    ),
    # V05a: nested groups, unrotated. Outer group 4x4 at pin (6,6) -> origin (4,4); inner 2x2 at local (2,2)
    # -> origin (5,5); leaf 1x1 at local (1,1) -> absolute bbox [5.5, 5.5, 1, 1].
    "v05_nested_groups.vsdx": base(
        {
            1: page(
                [
                    box(
                        10,
                        6,
                        6,
                        4,
                        4,
                        children="<Shapes>"
                        + box(
                            11,
                            2,
                            2,
                            2,
                            2,
                            children="<Shapes>"
                            + box(12, 1, 1, 1, 1, text="LEAF")
                            + "</Shapes>",
                        )
                        + "</Shapes>",
                    )
                ]
            )
        }
    ),
    # V05b: same outer group rotated by 90 degrees (Angle in radians).
    "v05_rotated_group.vsdx": base(
        {
            1: page(
                [
                    box(
                        10,
                        6,
                        6,
                        4,
                        4,
                        extra=cells(Angle="1.5707963267949"),
                        children="<Shapes>"
                        + box(12, 1, 1, 1, 1, text="LEAF")
                        + "</Shapes>",
                    )
                ]
            )
        }
    ),
    # V06: shape 2 takes its size from master 7 (no Width/Height cells), with its pin inside shape B's area.
    # A free connector end lands on B's border near that pin.
    "v06_master_inherited_geometry.vsdx": base(
        {
            1: page(
                [
                    A,
                    box(2, 5, 1, 2, 2, text="B"),
                    box(4, 4.05, 1.0, None, None, master=7, text="M"),
                    conn(3, 1.5, 1, 4.05, 1.0),
                ],
                [(3, "BeginX", 1)],
            )
        },
        masters=f'<?xml version="1.0" encoding="UTF-8"?><Masters xmlns="{V}"><Master ID="7" NameU="Valve"/></Masters>',
    ),
    # V07: BeginX natively glued to A; the end is only drawn onto B's border (no Connect for it).
    "v07_mixed_provenance.vsdx": base(
        {1: page([A, B, conn(3, 1.5, 1, 4.5, 1)], [(3, "BeginX", 1)])}
    ),
}


def book(sheets, calcpr="", shared=None):
    """sheets: [(name, part_name, sheet_xml_body)]"""
    ov = "".join(
        f'<Override PartName="/xl/worksheets/{p}" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for _, p, _ in sheets
    )
    if shared is not None:
        ov += '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
    m = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f"{ov}</Types>"
        ),
        "_rels/.rels": (
            f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PR}"><Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'
        ),
        "xl/workbook.xml": (
            f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{S}" xmlns:r="{R}"><sheets>'
            + "".join(
                f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>'
                for i, (n, _, _) in enumerate(sheets, 1)
            )
            + f"</sheets>{calcpr}</workbook>"
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PR}">'
            + "".join(
                f'<Relationship Id="rId{i}" Type="{WS}" Target="worksheets/{p}"/>'
                for i, (_, p, _) in enumerate(sheets, 1)
            )
            + (
                ""
                if shared is None
                else '<Relationship Id="rId99" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
            )
            + "</Relationships>"
        ),
    }
    for _, p, body in sheets:
        m[f"xl/worksheets/{p}"] = (
            f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{S}">{body}</worksheet>'
        )
    if shared is not None:
        m["xl/sharedStrings.xml"] = (
            f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{S}" count="{len(shared)}" uniqueCount="{len(shared)}">'
            + "".join(f"<si><t>{t}</t></si>" for t in shared)
            + "</sst>"
        )
    return m


def data(rows, ref):
    return f'<dimension ref="{ref}"/><sheetData>{rows}</sheetData>'


# A1=2, A2=3 ; B1=A1*A2 (cached 6) ; B2 shared master =A2*10 over B2:B4 with two shared children
CACHED = data(
    '<row r="1"><c r="A1"><v>2</v></c><c r="B1"><f>A1*A2</f><v>6</v></c></row>'
    '<row r="2"><c r="A2"><v>3</v></c><c r="B2"><f t="shared" ref="B2:B4" si="0">A2*10</f><v>30</v></c></row>'
    '<row r="3"><c r="A3"><v>4</v></c><c r="B3"><f t="shared" si="0"/><v>40</v></c></row>'
    '<row r="4"><c r="A4"><v>5</v></c><c r="B4"><f t="shared" si="0"/><v>50</v></c></row>',
    "A1:B4",
)
# Same formulas, never calculated: no <v> (what openpyxl and many generators write)
UNCACHED = data(
    '<row r="1"><c r="A1"><v>2</v></c><c r="B1"><f>A1*A2</f></c></row>'
    '<row r="2"><c r="A2"><v>3</v></c><c r="B2"><f>A2*10</f></c></row>'
    '<row r="3"><c r="A3"><v>0</v></c><c r="B3"><f>A1/A3</f></c></row>',
    "A1:B3",
)
# Cached error results
ERRORS = data(
    '<row r="1"><c r="A1"><v>0</v></c><c r="B1" t="e"><f>1/A1</f><v>#DIV/0!</v></c></row>'
    '<row r="2"><c r="B2" t="e"><f>#REF!+1</f><v>#REF!</v></c><c r="C2" t="e"><f>1/A1</f><v>#DIV/0!</v></c></row>',
    "A1:C2",
)

XLSX = {
    "x01_cached_shared.xlsx": book([("Calc", "sheet1.xml", CACHED)], shared=["label"]),
    "x02_uncached.xlsx": book([("Model", "sheet1.xml", UNCACHED)]),
    "x03_cached_errors.xlsx": book([("Errs", "sheet1.xml", ERRORS)]),
    # worksheet parts not named sheetN.xml (valid OOXML: the rels say where each sheet is)
    "x04_custom_part_names.xlsx": book(
        [("Inputs", "inputs.xml", CACHED), ("Out", "sheet2.xml", UNCACHED)]
    ),
    "x06_full_calc_on_load.xlsx": book(
        [("Model", "sheet1.xml", UNCACHED)],
        calcpr='<calcPr calcId="191029" fullCalcOnLoad="1"/>',
    ),
}


def _two_sheets(change=None, drop: str | None = None) -> dict[str, str]:
    """Sheets A and B with the same formulas; ``change`` edits the relationship part, ``drop`` removes one part."""
    m = book([("A", "sheet1.xml", CACHED), ("B", "sheet2.xml", CACHED)])
    rels = "xl/_rels/workbook.xml.rels"
    if change:
        m[rels] = change(m[rels])
    if drop:
        del m[drop]
    return m


def _prefixed(rels: str) -> str:
    return (
        rels.replace("<Relationship ", "<pr:Relationship ")
        .replace("<Relationships xmlns=", "<pr:Relationships xmlns:pr=")
        .replace("</Relationships>", "</pr:Relationships>")
    )


_B = 'Target="worksheets/sheet2.xml"'
XLSX.update(
    {
        "o1_conventional.xlsx": _two_sheets(),
        "o2_parent_dir.xlsx": _two_sheets(
            lambda r: r.replace(_B, 'Target="../xl/worksheets/sheet2.xml"')
        ),
        "o3_prefixed_rels.xlsx": _two_sheets(_prefixed),
        "o4_missing_target.xlsx": _two_sheets(drop="xl/worksheets/sheet2.xml"),
        "o5_absolute.xlsx": _two_sheets(
            lambda r: r.replace(_B, 'Target="/xl/worksheets/sheet2.xml"')
        ),
        "o6_outside_package.xlsx": _two_sheets(
            lambda r: r.replace(_B, 'Target="../../outside.xml"')
        ),
        "o7_external.xlsx": _two_sheets(
            lambda r: r.replace(
                _B, 'Target="https://example.invalid/x" TargetMode="External"'
            )
        ),
        "o8_duplicate_id.xlsx": _two_sheets(
            lambda r: r.replace('Id="rId2"', 'Id="rId1"')
        ),
    }
)
