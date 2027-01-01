"""Generic twins of the contract-derived texts that this public repository works on.

The real texts are controlled and live in the private project repository. The files listed in FILES keep
their structure (record ids, types, sections, tables, page anchors, slide shapes) and none of the wording.
Words come from a fixed list and are chosen by position, not by the word they replace; digits become X.

    python scripts/generic_canonical_text.py --check
    python scripts/generic_canonical_text.py --from <folder with the originals> --write

``--check`` needs no originals and runs in CI: it fails on any other word in these files.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import html
import importlib.util
import io
import json
import re
import sys
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MARKER = "GENERIC TWIN: synthetic text, not a source document"
CANONICAL = "docs/qplant/canonical_master"
REQUIREMENTS = "qplant/canonical_master/attributes/requirements.json"
SLIDES = "deepagent-handover-package/analysis/qsys_slide_dump.json"
FILES = [
    REQUIREMENTS,
    "qplant/canonical_master/MASTER_Input_full.md",
    f"{CANONICAL}/MASTER_Input_full.html",
    f"{CANONICAL}/slices/equations_library.html",
    f"{CANONICAL}/slices/flows_only.html",
    f"{CANONICAL}/slices/heat_loads.html",
    f"{CANONICAL}/slices/operational_scenarios.html",
    SLIDES,
    "deepagent-handover-package/analysis/qsys_analysis_report.md",
]
GENERATOR = "rtm_integration/automation/scripts/automation/improved_rtm_generator.py"
RTM_JSON = "rtm_integration/automation/data/rtm/requirements.json"
RTM_PAGE = "rtm_integration/automation/docs/rtm/QPLANT_RTM.md"
AUDIT = "docs/binary_migration/BINARY_REFERENCE_AUDIT.txt"
# Second copies that existing links use. The check keeps them identical to the first copy.
COPIES = {
    "qplant/canonical_master/MASTER_Input_full.html": f"{CANONICAL}/MASTER_Input_full.html",
    **{
        f"qplant/canonical_master/slices/{name}.html": f"{CANONICAL}/slices/{name}.html"
        for name in (
            "equations_library",
            "flows_only",
            "heat_loads",
            "operational_scenarios",
        )
    },
    "rtm_integration/docs/QPLANT_RTM_Engineering_Handover.md": RTM_PAGE,
}
AUDIT_NOTE = "[line text removed: it quoted a controlled document]"
# Made generic after everything else, so that adding them left every other word choice unchanged.
LATE_ROWS = {"REQ-130", "REQ-131"}
WORDS = [
    "amber",
    "angle",
    "apple",
    "arrow",
    "autumn",
    "basket",
    "beacon",
    "birch",
    "blanket",
    "border",
    "bottle",
    "branch",
    "bright",
    "bronze",
    "brush",
    "button",
    "candle",
    "canvas",
    "carpet",
    "castle",
    "cedar",
    "circle",
    "cloud",
    "clover",
    "copper",
    "corner",
    "cotton",
    "cradle",
    "crystal",
    "dahlia",
    "desert",
    "diamond",
    "eagle",
    "ember",
    "evening",
    "falcon",
    "feather",
    "fiddle",
    "flower",
    "forest",
    "garden",
    "gentle",
    "ginger",
    "golden",
    "granite",
    "grass",
    "harbor",
    "harvest",
    "hazel",
    "hollow",
    "honey",
    "ivory",
    "jasmine",
    "kettle",
    "ladder",
    "lantern",
    "laurel",
    "lemon",
    "lily",
    "linen",
    "maple",
    "marble",
    "meadow",
    "mellow",
    "mirror",
    "morning",
    "mosaic",
    "nectar",
    "olive",
    "orange",
    "orchard",
    "otter",
    "pebble",
    "pepper",
    "pillow",
    "planet",
    "pocket",
    "poppy",
    "purple",
    "quarry",
    "rabbit",
    "raven",
    "ribbon",
    "river",
    "rocket",
    "saffron",
    "scarlet",
    "silver",
    "spring",
    "stone",
    "summer",
    "teapot",
    "thistle",
    "timber",
    "tulip",
    "velvet",
    "violet",
    "walnut",
    "willow",
    "winter",
    "wooden",
    "yellow",
    "ant",
    "bee",
    "elm",
    "fig",
    "jam",
    "oak",
    "owl",
    "sky",
    "tea",
    "toy",
]
TRIGGERS = {"shall", "must", "should", "required"}
RECORD = re.compile(r"\b(?:REQ|SEC|TAB|TBL|FIG|EQ|EQN|PARA)-\d+\b")
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
NUMBERING = re.compile(r"^(\s*#{1,6}\s+)?(\d+(?:\.\d+)*\.?)(?=\s)")
# Slide dump: the only string fields that keep their value.
SLIDE_KEEP = {"type", "created", "modified", "comments"}


# Every keyword the RTM generator's own rules look for. These words stay, so its results stay the same.
RULES = [
    "4.5k",
    "acceptance",
    "analysis",
    "calculation",
    "capacity",
    "cell",
    "cold box",
    "cold compressor",
    "compatibility",
    "compression",
    "compressor",
    "connection",
    "construction",
    "control",
    "critical",
    "cryomodule",
    "demonstration",
    "design",
    "distribution",
    "document",
    "efficiency",
    "expander",
    "flow",
    "function",
    "header",
    "high pressure",
    "infrastructure",
    "inspection",
    "interface",
    "interlock",
    "lifetime",
    "line",
    "material",
    "may",
    "must",
    "operation",
    "overall",
    "performance",
    "piping",
    "power",
    "pressure vessel",
    "project",
    "protection",
    "purge",
    "qcell",
    "qrb",
    "qvb",
    "rate",
    "recommended",
    "refrigeration",
    "review",
    "safety",
    "scenario",
    "shall",
    "should",
    "system",
    "test",
    "transition",
    "turbine",
    "utility",
    "warm compressor",
    "wcs",
    "cc",
    "hp",
]
UNITS = {
    "k",
    "l",
    "g",
    "s",
    "days",
    "day",
    "years",
    "year",
    "cycles",
    "cycle",
    "hours",
    "hour",
    "bar",
    "months",
    "month",
}
QUIET = [word for word in WORDS if not any(rule in word for rule in RULES)]
SAME = [
    "sbs_l0",
    "sbs_l1",
    "sbs_l2",
    "sbs_l3",
    "requirement_type",
    "verification_method",
    "priority",
    "rationale",
    "category",
    "parent_requirements",
    "child_requirements",
    "status",
    "req_id",
]


SHORT = [word for word in WORDS if len(word) <= 5]
TINY = [word for word in WORDS if len(word) == 3]
WIDTH = 80  # the Markdown line limit: a twin must not add lines over it


def too_long(line: str) -> bool:
    """The linter's own rule: over the limit, and not just because of the last word."""
    return " " in line[WIDTH:]


# The report named the real specification as its source. Its texts are synthetic now.
REPORT_CLAIMS = {
    "provides a comprehensive breakdown of the QPLANT cryogenic system requirements "
    "extracted from the technical specification document "
    '"Addendum II - Cryoplant Technical Requirements". The RTM': (
        "shows the structure of a QPLANT requirements breakdown. Its requirement texts "
        "and values are synthetic and must not be used for engineering. The RTM"
    ),
    "generated automatically from the QPLANT technical requirements specification.": (
        "generated automatically from synthetic requirement texts, not from a specification."
    ),
}
REPORT_HEAD = "Requirements Traceability Matrix\n## Engineering Handover Document"


class TwinError(RuntimeError):
    """A twin does not have the structure of its original."""


def generator_records(path: Path) -> list[dict[str, Any]]:
    """Run the RTM generator. It opens a PDF on a machine that no longer exists and ignores what it reads."""
    spec = importlib.util.spec_from_file_location("rtm_generator_for_twin", path)
    if spec is None or spec.loader is None:
        raise TwinError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    generator = module.ImprovedCryoplantRTMGenerator()
    with mock.patch("builtins.open", lambda *_a, **_k: io.StringIO("")):
        records = generator.extract_requirements_from_pdf_text()
    return generator.establish_parent_child_relationships(records)


def rtm_literals(source: str) -> list[dict[str, ast.Constant]]:
    """The string constants of the generator's embedded requirement records."""
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Dict):
            row = {
                k.value: v
                for k, v in zip(node.keys, node.values)
                if isinstance(k, ast.Constant)
            }
            if isinstance(row.get("req_id"), ast.Constant) and isinstance(
                row.get("description"), ast.Constant
            ):
                out.append(row)
    return out


def shape(criteria: str) -> str:
    return re.sub(r"\d+(?:\.\d+)?", "N", criteria)


def rtm_text(source: str, seed: int) -> str:
    pick, low, numbers = Picker(str(seed)), source.lower(), {}
    kept = [m.span() for rule in RULES for m in re.finditer(re.escape(rule), low)]

    def swap(match: re.Match[str]) -> str:
        word = match.group(0)
        if word[0].isdigit():
            start = numbers.setdefault(word, len(numbers) + 1)
            digits = iter(str((start + i) % 9 + 1) for i in range(len(word)))
            return "".join(next(digits) if ch.isdigit() else ch for ch in word)
        if word.lower() in UNITS or any(
            a < match.end() and match.start() < b for a, b in kept
        ):
            return word
        return pick.choice([word for word in QUIET if len(word) <= 6])

    return re.sub(r"\d(?:[\d.,]*\d)?|[^\W\d_]+", swap, source)


def relabel(report: str) -> str:
    """Report text or template that says what it holds. Refuses one it does not recognize."""
    for claim, honest in REPORT_CLAIMS.items():
        if report.count(claim) + report.count(honest) != 1:
            raise TwinError("the RTM report no longer has the sentence to replace")
        report = report.replace(claim, honest)
    return report.replace(REPORT_HEAD, REPORT_HEAD.replace("\n", f"\n\n{MARKER}.\n", 1))


def rtm_files(originals: Path) -> dict[str, str]:
    """Generator, its JSON and its page. Refuses a twin that the generator would classify differently."""
    source = (originals / GENERATOR).read_text(encoding="utf-8")
    old = {r["req_id"]: r for r in generator_records(originals / GENERATOR)}
    spec = importlib.util.spec_from_file_location(
        "rtm_rules_for_twin", originals / GENERATOR
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rules = module.ImprovedCryoplantRTMGenerator()

    def results(text: str) -> tuple[Any, ...]:
        return (
            rules._assign_to_sbs("", text),
            rules._determine_requirement_type(text),
            rules._determine_priority(text),
            rules._determine_verification_method(text),
            rules._generate_rationale(text),
            shape(rules._generate_acceptance_criteria(text)),
        )

    offsets, total = [0], 0
    raw = source.encode("utf-8")
    for line in raw.splitlines(keepends=True):
        total += len(line)
        offsets.append(total)
    edits, swaps = [], {}
    for index, row in enumerate(rtm_literals(source)):
        text = row["description"].value
        joined = f"{text} | {row['numerical_value'].value}"
        for attempt in range(5000):
            new_text, new_value = rtm_text(joined, 1_000_003 * index + attempt).split(
                " | "
            )
            label = "**Description:** "
            wraps = too_long(label + text) or not too_long(label + new_text)
            if wraps and results(new_text) == results(text):
                break
        else:
            raise TwinError(
                f"record {index}: no generic text keeps the generator's results"
            )
        if row["numerical_value"].value == "N/A":
            new_value = "N/A"
        section = rtm_text(
            row["section"].value,
            77
            + sorted({r["source_section"] for r in old.values()}).index(
                row["section"].value
            ),
        )
        for key, new in (
            ("description", new_text),
            ("numerical_value", new_value),
            ("section", section),
        ):
            node = row[key]
            edits.append(
                (
                    offsets[node.lineno - 1] + node.col_offset,
                    offsets[node.end_lineno - 1] + node.end_col_offset,
                    json.dumps(new, ensure_ascii=False).encode("utf-8"),
                )
            )
            swaps[node.value] = new
        swaps[rules._generate_acceptance_criteria(text)] = (
            rules._generate_acceptance_criteria(new_text)
        )
    for start, end, new in sorted(edits, reverse=True):
        raw = raw[:start] + new + raw[end:]
    page = (originals / RTM_PAGE).read_text(encoding="utf-8")
    for value in sorted(swaps, key=len, reverse=True):
        if len(value) > 8:
            page = page.replace(value, swaps[value])
    marker = f"# {MARKER}: the requirement records below\n"
    anchor = b"        requirements_data = ["
    raw = raw.replace(anchor, b"        " + marker.encode() + anchor, 1)
    return {
        GENERATOR: relabel(raw.decode("utf-8")),
        RTM_PAGE: relabel(page),
    }


def rtm_json(generator: Path) -> str:
    return json.dumps(generator_records(generator), indent=2, ensure_ascii=False) + "\n"


def audit(source: str) -> str:
    """The audit lists where file names were mentioned. Path and line number stay; quoted lines of controlled texts go."""
    quoted = (*FILES, *COPIES, RTM_PAGE, "docs/qps_offer_rtm_evaluation/")
    return "\n".join(
        (
            ":".join([*line.split(":", 2)[:2], AUDIT_NOTE])
            if line.startswith(quoted)
            else line
        )
        for line in source.split("\n")
    )


def rtm_foreign_words(source: str) -> list[str]:
    allowed = {*QUIET, *UNITS, "n", "a"}
    texts = [
        row[key].value
        for row in rtm_literals(source)
        for key in ("description", "section", "numerical_value")
    ]
    return sorted(
        {
            w
            for text in texts
            for w in re.findall(r"[^\W\d_]+", text)
            if w.lower() not in allowed
            and not any(part in w.lower() for r in RULES for part in r.split())
        }
    )


class Picker:
    """Repeatable word choice. It depends on the seed and on how many words were chosen before."""

    def __init__(self, seed: str) -> None:
        self.seed, self.count = seed, 0

    def choice(self, words: list[str]) -> str:
        self.count += 1
        digest = hashlib.sha256(f"{self.seed}/{self.count}".encode()).digest()
        return words[int.from_bytes(digest[:8], "big") % len(words)]


class Twinner:
    def __init__(self, seed: int = 2026) -> None:
        self.seed, self.seen = seed, {}

    def text(self, source: str, attempt: int = 0, words: list[str] = WORDS) -> str:
        """Equal text gives equal output. The choice depends on first appearance only."""
        ordinal = self.seen.setdefault(source, len(self.seen))
        pick = Picker(f"{self.seed}/{ordinal}/{attempt}")

        def swap(match: re.Match[str]) -> str:
            word = match.group(0)
            if word.lower() in TRIGGERS:
                return word
            return "X" if any(ch.isdigit() for ch in word) else pick.choice(words)

        out, position = [], 0
        for match in RECORD.finditer(source):
            out += [
                WORD.sub(swap, source[position : match.start()].replace("_", " ")),
                match.group(0),
            ]
            position = match.end()
        return "".join(out) + WORD.sub(swap, source[position:].replace("_", " "))

    def line(self, source: str) -> str:
        number = NUMBERING.match(source)
        head = number.group(0) if number else ""
        return head + self.text(source[len(head) :])

    def markdown(self, source: str) -> str:
        """Line for line. Short lines stay short and different headings stay different, as the linter requires."""
        out, headings = [], {}
        for line in source.split("\n"):
            number = NUMBERING.match(line)
            head = number.group(0) if number else ""
            body = line[len(head) :]
            for attempt in range(200):
                twin = head + self.text(
                    body,
                    attempt,
                    WORDS if not attempt else SHORT if attempt < 100 else TINY,
                )
                fits = too_long(line) or not too_long(twin)
                title = twin.lstrip("# ") if line.startswith("#") else ""
                if fits and (
                    not title
                    or headings.get(title, line.lstrip("# ")) == line.lstrip("# ")
                ):
                    break
            if title:
                headings[title] = line.lstrip("# ")
            out.append(twin)
        out[0] = f"{re.match(r'#* *', out[0]).group(0)}{MARKER}"
        return "\n".join(out)

    def page(self, source: str) -> str:
        """HTML: tags, ids and links stay; text between tags goes. Style blocks hold no text."""
        parts = re.split(
            r"(<style.*?</style>|<!--.*?-->|<[^>]+>)", source, flags=re.DOTALL
        )
        out = []
        for part in parts:
            if part.startswith("<!--"):
                out.append("<!-- -->")
            elif part.startswith("<"):
                out.append(
                    re.sub(r'\s(?:title|alt|content)="[^"]*"', "", part)
                    if "charset" not in part
                    else part
                )
            else:
                out.append(html.escape(self.line(html.unescape(part)), quote=False))
        twin = "".join(out)
        twin = re.sub(
            r"<title>.*?</title>",
            f"<title>{MARKER}</title>",
            twin,
            count=1,
            flags=re.DOTALL,
        )
        return re.sub(
            r"(<h[12][^>]*>).*?(</h[12]>)",
            rf"\g<1>{MARKER}\g<2>",
            twin,
            count=1,
            flags=re.DOTALL,
        )

    def requirements(
        self, rows: list[dict[str, Any]], late: bool = False
    ) -> list[dict[str, Any]]:
        """One pass per group: rows of the other group are returned as they are."""
        return [
            (
                {
                    **row,
                    "text": self.text(row["text"]),
                    "section": self.line(row["section"]),
                }
                if (row["id"] in LATE_ROWS) == late
                else row
            )
            for row in rows
        ]

    def slides(self, node: Any, key: str = "") -> Any:
        if isinstance(node, dict):
            return {k: self.slides(v, k) for k, v in node.items()}
        if isinstance(node, list):
            return [self.slides(item, key) for item in node]
        if not isinstance(node, str) or key in SLIDE_KEEP:
            return node
        return self.text(node)


def build(originals: Path) -> dict[str, str]:
    twinner, out = Twinner(), {}
    for name in FILES:
        source = (originals / name).read_text(encoding="utf-8")
        if name.endswith(".md"):
            out[name] = twinner.markdown(source)
        elif name.endswith(".html"):
            out[name] = twinner.page(source)
        else:
            data = json.loads(source)
            if name == SLIDES:
                twin: Any = {
                    "extraction_info": {**data["extraction_info"], "note": MARKER},
                    "presentations": twinner.slides(data["presentations"]),
                }
            else:
                twin = twinner.requirements(data)
            out[name] = json.dumps(twin, indent=2, ensure_ascii=False) + "\n"
    rows = twinner.requirements(json.loads(out[REQUIREMENTS]), late=True)
    out[REQUIREMENTS] = json.dumps(rows, indent=2, ensure_ascii=False) + "\n"
    out.update(rtm_files(originals))
    out.update({copy: out[first] for copy, first in COPIES.items()})
    out[AUDIT] = audit((originals / AUDIT).read_text(encoding="utf-8"))
    return out


def strings(node: Any, key: str = "") -> list[str]:
    if isinstance(node, dict):
        return [
            s
            for k, v in node.items()
            if k not in ("extraction_info", "id")
            for s in strings(v, k)
        ]
    if isinstance(node, list):
        return [s for item in node for s in strings(item, key)]
    return [node] if isinstance(node, str) and key not in SLIDE_KEEP else []


def foreign_words(name: str, source: str) -> list[str]:
    if name.endswith(".json"):
        source = "\n".join(strings(json.loads(source)))
    elif name.endswith(".html"):
        source = re.sub(r"<style.*?</style>|<!-- -->", " ", source, flags=re.DOTALL)
        loose = " ".join(re.findall(r'\s(?:title|alt|content)="([^"]*)"', source))
        source = html.unescape(re.sub(r"<[^>]+>", "\n", source)) + "\n" + loose
    source = RECORD.sub(" ", source.replace(MARKER, " "))
    allowed = {*WORDS, *TRIGGERS, "x"}
    return sorted(
        {
            w
            for line in source.split("\n")
            for w in WORD.findall(NUMBERING.sub(" ", line).replace("_", " "))
            if w.lower() not in allowed
        }
    )


def problems(root: Path = ROOT) -> list[str]:
    out = []
    for name in FILES:
        if not (root / name).is_file():
            out.append(f"{name}: missing")
            continue
        source = (root / name).read_text(encoding="utf-8")
        words = foreign_words(name, source)
        if words:
            out.append(
                f"{name}: {len(words)} word(s) not on the generic list; real text belongs in the private repository"
            )
        if name != REQUIREMENTS and MARKER not in source:
            out.append(f"{name}: the generic twin marker is missing")
    generator = root / GENERATOR
    for name in (GENERATOR, RTM_PAGE):
        report = (root / name).read_text(encoding="utf-8")
        if f"\n{MARKER}.\n" not in report or any(c in report for c in REPORT_CLAIMS):
            out.append(f"{name}: the report does not say that its text is synthetic")
    if rtm_foreign_words(generator.read_text(encoding="utf-8")):
        out.append(
            f"{GENERATOR}: a requirement record has words that are not on the generic list"
        )
    if (root / RTM_JSON).read_text(encoding="utf-8") != rtm_json(generator):
        out.append(f"{RTM_JSON}: not the output of {GENERATOR}")
    page = (root / RTM_PAGE).read_text(encoding="utf-8")
    known = {
        row["description"].value
        for row in rtm_literals(generator.read_text(encoding="utf-8"))
    }
    stated = re.findall(r"^\*\*Description:\*\* (.*)$", page, flags=re.MULTILINE)
    if not stated or set(stated) - known:
        out.append(f"{RTM_PAGE}: a description does not come from the generator")
    out += [
        f"{copy}: differs from {first}"
        for copy, first in COPIES.items()
        if (root / copy).read_bytes() != (root / first).read_bytes()
    ]
    text = (root / AUDIT).read_text(encoding="utf-8")
    if audit(text) != text:
        out.append(f"{AUDIT}: quotes a line of a controlled text")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="check the tracked twins; needs no originals",
    )
    parser.add_argument(
        "--from", dest="originals", type=Path, help="folder with the originals"
    )
    parser.add_argument(
        "--write", action="store_true", help="replace the tracked twins"
    )
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    if args.originals:
        twins = build(args.originals)
        stale = [
            n
            for n, t in twins.items()
            if (args.root / n).read_text(encoding="utf-8") != t
        ]
        if args.write:
            for name, text in twins.items():
                (args.root / name).write_text(text, encoding="utf-8", newline="\n")
            (args.root / RTM_JSON).write_text(
                rtm_json(args.root / GENERATOR), encoding="utf-8", newline="\n"
            )
        print(
            f"GENERIC_TEXTS={'WRITTEN' if args.write else 'STALE' if stale else 'CURRENT'} changed={len(stale)}"
        )
        if stale and not args.write:
            return 1
    found = problems(args.root)
    print("\n".join(found) or "GENERIC_TEXTS_CHECK=PASS")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
