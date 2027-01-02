"""Paint-order splitter (SVG-ENGINE W1).

Collects paint atoms in exact XML traversal order and splits subtrees at nested layer boundaries, so each
contiguous run of atoms has exactly one owning native layer. Re-assembling the runs in order reproduces the
source paint order; wrapping each run in its owner's optional-content group gives per-layer switches.

Two things cross run boundaries and need care:

* Opacity on a group that spans several runs applies once to the combined group. Such runs carry ``groups``
  (outermost first); ``isolated_svg`` leaves that opacity out and the PDF builder applies it to the whole group.
* A clone, gradient or clip may reference content of another run. ``isolated_svg`` copies it into ``defs``.

A stylesheet paints nothing but applies to the whole document, so every run carries all of them. A rule that
matches differently once the other runs are gone (``#A + #B rect``) is refused.

What cannot be split faithfully raises ``ValueError`` instead of drawing something else.
"""

from __future__ import annotations

import copy
import re

from lxml import etree

from .ingress import CSS_URL, XINK, simple

_SKIP = ("defs", "metadata", "namedview", "title", "desc", "style")
ROOT_OWNER = "__ROOT__"
_MARK = "svg-engine-mark"
_OPACITY = re.compile(r"(?<![-\w])opacity\s*:\s*([^;]+);?", re.IGNORECASE)
_MASK = re.compile(r"(?<![-\w])mask\s*:\s*([^;]+)", re.IGNORECASE)
_CSS_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def _opacity(e) -> float:
    """Group opacity of an element; a ``style`` declaration overrides the presentation attribute."""
    m = _OPACITY.search(e.get("style") or "")
    raw = (m.group(1) if m else e.get("opacity") or "1").replace("!important", "")
    raw = raw.strip()
    value = float(raw[:-1]) / 100 if raw.endswith("%") else float(raw)
    return min(1.0, max(0.0, value))


def _has_mask(e) -> bool:
    m = _MASK.search(e.get("style") or "")
    return (m.group(1) if m else e.get("mask") or "none").strip().lower() != "none"


def _stylesheet_targets(root):
    """Simple selectors (``g``, ``.class``, ``#id``) whose rules set opacity or a mask."""
    found = set()
    for e in root.iter():
        if simple(e) == "style":
            css = re.sub(r"/\*.*?\*/", "", "".join(e.itertext()), flags=re.DOTALL)
            for selector, body in _CSS_RULE.findall(css):
                if _OPACITY.search(body) or _MASK.search(body):
                    found.update(re.findall(r"[.#]?[\w-]+|\*", selector))
    return found


def _at(root, path):
    for i in path:
        root = root[i]
    return root


def _check_splittable(root, runs):
    """Refuse compositing that changes when a group is drawn in parts."""
    parts = {}
    for run in runs:
        for path in {p[:i] for p in run["atoms"] for i in range(1, len(p))}:
            parts[path] = parts.get(path, 0) + 1
    css = _stylesheet_targets(root)
    for path in sorted(p for p, n in parts.items() if n > 1):
        e = _at(root, path)
        name = e.get("id") or "/".join(map(str, path))
        if _has_mask(e):
            raise ValueError("UNSPLITTABLE_COMPOSITING:mask:" + name)
        own = {"*", simple(e), "#" + (e.get("id") or "")}
        own.update("." + c for c in (e.get("class") or "").split())
        if css & own:
            raise ValueError("UNSPLITTABLE_COMPOSITING:stylesheet:" + name)


def paint_atoms(root):
    """Return ``(atoms, runs)``. An atom is a paint subtree with no nested layer inside; a run is a maximal
    sequence of consecutive atoms with the same owner layer and the same opacity groups. Content outside any
    layer is owned by ``__ROOT__``. ``run["groups"]`` lists ``(path, opacity)`` of each translucent group that
    spans more than one run; opacity that stays inside one run is left to the SVG renderer.
    """
    atoms = []
    layerids = {
        x.get("id")
        for x in root.iter()
        if simple(x) == "g" and x.get(XINK + "groupmode") == "layer"
    }

    def has_nested_layer(e):
        return any(
            z is not e and z.get("id") in layerids and simple(z) == "g"
            for z in e.iter()
        )

    def walk(e, path, owner, ancestor_ids, groups=()):
        tag = simple(e)
        if tag in _SKIP or not tag:
            return
        within = groups
        if tag == "g" and _opacity(e) < 1:
            within = groups + ((path, _opacity(e)),)
        if tag == "g" and e.get(XINK + "groupmode") == "layer":
            owner = e.get("id")
            ancestor_ids = ancestor_ids + [owner]
            for i, child in enumerate(e):
                walk(child, path + (i,), owner, ancestor_ids, within)
            return
        if tag == "svg" or (tag == "g" and has_nested_layer(e)):
            for i, child in enumerate(e):
                walk(child, path + (i,), owner, ancestor_ids, within)
            return
        atoms.append(
            {
                "owner": owner if owner is not None else ROOT_OWNER,
                "path": path,
                "ancestors": ancestor_ids,
                "groups": groups,
            }
        )

    walk(root, (), None, [])
    runs = []
    for atom in atoms:
        key = (atom["owner"], atom["groups"])
        if not runs or key != (runs[-1]["owner"], runs[-1]["groups"]):
            runs.append(
                {
                    "owner": atom["owner"],
                    "atoms": [],
                    "ancestors": atom["ancestors"],
                    "groups": atom["groups"],
                }
            )
        runs[-1]["atoms"].append(atom["path"])
    uses = [g for run in runs for g in run["groups"]]
    for run in runs:
        run["groups"] = tuple(g for g in run["groups"] if uses.count(g) > 1)
    _check_splittable(root, runs)
    return atoms, runs


def _references(e):
    """Ids this element points at through ``href`` or ``url(#id)``, in attributes or stylesheet rules."""
    if simple(e) == "style":
        for m in CSS_URL.finditer("".join(e.itertext())):
            if m.group(2).strip().startswith("#"):
                yield m.group(2).strip()[1:]
    for attr, value in e.attrib.items():
        if etree.QName(attr).localname == "href" and value.strip().startswith("#"):
            yield value.strip()[1:]
        for m in CSS_URL.finditer(value):
            if m.group(2).strip().startswith("#"):
                yield m.group(2).strip()[1:]


def _restore_references(root, target, split):
    """Copy content of other runs that this run references into ``defs`` of ``target``.

    ``split``: ids of groups that are only partly present in ``target``.
    """
    source = {e.get("id"): e for e in root.iter() if simple(e) and e.get("id")}
    present = {e.get("id") for e in target.iter() if simple(e)}
    queue = [
        e
        for e in target.iter()
        if simple(e) and not any(simple(a) in _SKIP for a in e.iterancestors())
    ]
    seen, missing = set(), {}
    while queue:
        for rid in _references(queue.pop()):
            if rid in seen or rid not in source:
                continue
            seen.add(rid)
            found = source[rid]
            if any(x.get(XINK + "groupmode") == "layer" for x in found.iter()):
                # A clone of a layer would have to follow that layer's switch.
                raise ValueError("REFERENCE_TO_LAYER:" + rid)
            if rid in split:
                raise ValueError("REFERENCE_TO_SPLIT_GROUP:" + rid)
            if rid not in present:
                missing[rid] = found
            queue += [e for e in found.iter() if simple(e)]
    outer = [
        e
        for e in missing.values()
        if not any(a.get("id") in missing for a in e.iterancestors())
    ]
    if outer:
        defs = etree.Element(etree.QName(etree.QName(target).namespace, "defs"))
        for e in outer:
            clone = copy.deepcopy(e)
            clone.tail = None
            defs.append(clone)
        target.insert(0, defs)


def _carry_stylesheets(root, target):
    """Give ``target`` every stylesheet of ``root``, in source order, wherever the source keeps them."""
    for e in [e for e in target.iter() if simple(e) == "style"]:
        e.getparent().remove(e)
    sheets = [copy.deepcopy(e) for e in root.iter() if simple(e) == "style"]
    for sheet in reversed(sheets):
        sheet.tail = None
        target.insert(0, sheet)


def _rule_matcher(root):
    """Matcher over every stylesheet rule of ``root``, or ``None`` without stylesheets.

    Uses the selector library CairoSVG renders with, so both read a rule the same way.
    """
    sheets = ["".join(e.itertext()) for e in root.iter() if simple(e) == "style"]
    if not sheets:
        return None
    import cssselect2
    import tinycss2

    matcher = cssselect2.Matcher()
    for rule in tinycss2.parse_stylesheet("\n".join(sheets)):
        if rule.type == "qualified-rule":
            name = tinycss2.serialize(rule.prelude).strip()
            for selector in cssselect2.compile_selector_list(rule.prelude):
                matcher.add_selector(selector, (rule.source_line, name))
    return matcher


def _matches(matcher, root, wanted=None):
    """``[(mark, matched rules)]`` for each marked element, limited to the marks in ``wanted``."""
    import cssselect2

    return [
        (mark, [m[-1] for m in matcher.match(e)])
        for e in cssselect2.ElementWrapper.from_xml_root(root).iter_subtree()
        if (mark := e.etree_element.get(_MARK)) is not None
        and (wanted is None or mark in wanted)
    ]


def _check_rules_still_match(matcher, source, target):
    """Refuse a run in which an element gained or lost a stylesheet rule; then remove the marks."""
    after = _matches(matcher, target)
    before = dict(_matches(matcher, source, {mark for mark, _ in after}))
    for mark, rules in after:
        if rules != before[mark]:
            changed = set(rules) ^ set(before[mark])
            raise ValueError(
                "UNSPLITTABLE_STYLESHEET:" + ";".join(sorted(n for _, n in changed))
            )
    for e in target.iter():
        if simple(e):
            e.attrib.pop(_MARK, None)


def isolated_svg(root, run) -> bytes:
    """SVG bytes containing only this run's paint atoms plus their ancestor context (groups, transforms,
    styles, ``defs``) and whatever they reference. Layers on the path are forced visible: visibility is applied
    later by optional content. Opacity of ``run["groups"]`` is left out: the PDF builder applies it once.
    """
    matcher = _rule_matcher(root)
    if matcher:
        root = copy.deepcopy(root)
        for i, e in enumerate(e for e in root.iter() if simple(e)):
            if simple(e) != "style":
                e.set(_MARK, str(i))
    keep = set(run["atoms"])
    ancestors = set()
    for p in keep:
        for i in range(len(p) + 1):
            ancestors.add(p[:i])
    target = copy.deepcopy(root)
    for path, _alpha in run.get("groups", ()):
        e = _at(target, path)
        e.attrib.pop("opacity", None)
        if e.get("style"):
            e.set("style", _OPACITY.sub("", e.get("style")))
    split = {_at(root, p).get("id") for p in ancestors - keep} - {None}

    def prune(e, p=()):
        if p in keep:
            return
        if p and simple(e) in ("defs", "metadata", "namedview"):
            return
        for i in reversed(range(len(e))):
            child = e[i]
            cp = p + (i,)
            if cp not in ancestors and simple(child) not in (
                "defs",
                "metadata",
                "namedview",
            ):
                e.remove(child)
            else:
                prune(child, cp)
        if simple(e) == "g" and e.get(XINK + "groupmode") == "layer":
            st = e.get("style") or ""
            e.set("style", re.sub(r"display\s*:\s*none", "display:inline", st))
            if e.get("display") == "none":
                # A presentation attribute hides the layer too; visibility is applied by optional content.
                del e.attrib["display"]

    prune(target)
    _carry_stylesheets(root, target)
    _restore_references(root, target, split)
    if matcher:
        _check_rules_still_match(matcher, root, target)
    return etree.tostring(target, encoding="utf-8")
