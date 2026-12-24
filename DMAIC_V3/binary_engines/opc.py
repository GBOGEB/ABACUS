"""OPC relationship resolution shared by the engines that read ZIP packages (XLSX, PPTX; VSDX can follow).

One rule, read-only: a relationship part lives at <dir>/_rels/<name>.rels next to its source part, and an internal
target is resolved against the source part's directory (or the package root when it starts with "/"), then
normalised. A target that leaves the package, is external, or names a part that is not in the package does not
resolve; it is returned as an issue so the caller can report it instead of silently skipping it.
"""

from __future__ import annotations

import posixpath
import urllib.parse
import zipfile


def rels_part(source_part: str) -> str:
    d, n = posixpath.split(source_part)
    return posixpath.join(d, "_rels", n + ".rels")


def resolve(source_part: str, target: str) -> str | None:
    """Package part name for an internal target, or None when it would leave the package."""
    t = urllib.parse.unquote(target or "")
    if not t:
        return None
    base = "" if t.startswith("/") else posixpath.dirname(source_part)
    p = posixpath.normpath(posixpath.join(base, t.lstrip("/")))
    if p.startswith("../") or p == ".." or p == ".":
        return None
    return p


def relationships(
    zf: zipfile.ZipFile, source_part: str
) -> tuple[dict[str, dict], list[dict]]:
    """``({rId: {"part", "type", "target"}}, issues)`` for one source part. Element names match by local name."""
    from lxml import (
        etree,
    )  # here, so engines that import this module start without lxml

    names = set(zf.namelist())
    rp = rels_part(source_part)
    if rp not in names:
        return {}, []
    out, issues = {}, []
    root = etree.fromstring(zf.read(rp))
    for el in root.iter():
        if not isinstance(el.tag, str) or etree.QName(el).localname != "Relationship":
            continue
        rid, target = el.get("Id"), el.get("Target") or ""
        if not rid:
            issues.append({"target": target, "why": "missing_id"})
            continue
        if rid in out:
            issues.append({"id": rid, "target": target, "why": "duplicate_id"})
            continue
        if (el.get("TargetMode") or "").lower() == "external":
            out[rid] = {
                "part": None,
                "type": el.get("Type"),
                "target": target,
                "external": True,
            }
            continue
        part = resolve(source_part, target)
        if part is None:
            issues.append({"id": rid, "target": target, "why": "outside_package"})
        elif part not in names:
            issues.append(
                {"id": rid, "target": target, "part": part, "why": "missing_part"}
            )
        out[rid] = {
            "part": part if part in names else None,
            "type": el.get("Type"),
            "target": target,
        }
    return out, issues
