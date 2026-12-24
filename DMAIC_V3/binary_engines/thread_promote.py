"""Two link levels, one rule for moving up.

  mycelium       deep/keb_candidates.jsonl - every candidate link, alias and similarity, with its evidence. Regenerated.
  golden thread  GOLDEN_THREAD.jsonl       - accepted links only (source -> requirement -> object -> verification -> decision).
                                             Append-only, never regenerated, never written by a reader.

A candidate moves up only with BOTH an authority (who accepts it) and evidence (where it is written or shown).
A link whose only evidence is geometry (GEOMETRIC_TOUCH) needs --reviewed: a person looked at the drawing.
A relation that is still DEFER must be given a typed --relation by the authority; the tool never types it.
The authority and the relation must be listed in the owner-held PROMOTION_REGISTRY.yaml in ESTATE_HOME (template:
PROMOTION_REGISTRY.example.yaml); without it nothing is promoted. --digest names the file version that was reviewed.

    python -I -X utf8 DMAIC_V3/binary_engines/thread_promote.py list [--grep TEXT]
    python -I -X utf8 DMAIC_V3/binary_engines/thread_promote.py promote <source_locator> --authority "<name>" --evidence "<doc/page>" --digest <sha256 prefix> [--relation process_flow] [--reviewed]
    python -I -X utf8 DMAIC_V3/binary_engines/thread_promote.py show
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from estate_spec import ESTATE  # noqa: E402

EST = ESTATE
MYC = EST / "deep" / "keb_candidates.jsonl"
GOLD = EST / "GOLDEN_THREAD.jsonl"
REGISTRY = EST / "PROMOTION_REGISTRY.yaml"
_BINARY = getattr(os, "O_BINARY", 0)  # Windows: no newline translation
REQUIRED = (
    "statement",
    "from",
    "to",
    "source_locator",
    "source_digest",
    "evidence",
    "drawn",
    "drawn_direction",
)


def registry() -> dict | None:
    """The owner's lists, None without a registry, or ValueError when it is not two lists of names."""
    if not REGISTRY.exists():
        return None
    import yaml

    try:
        data = yaml.safe_load(REGISTRY.read_text("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError):
        raise ValueError("it is not readable YAML") from None
    if not isinstance(data, dict):
        raise ValueError("it must hold the lists 'authorities' and 'relations'")
    lists = {}
    for key in ("authorities", "relations"):
        names = data.get(key)
        if not isinstance(names, list) or not all(
            isinstance(n, str) and n.strip() for n in names
        ):
            raise ValueError(f"{key!r} must be a list of names")
        lists[key] = {n.strip() for n in names}
    return lists


class Busy(Exception):
    pass


class Lock:
    """Kernel lock on a persistent guard file next to the golden thread.

    The operating system releases the lock when its holder exits, however it exits, so a crashed writer never
    leaves a lock behind and no lock is ever taken over by age. The guard file itself is never deleted.
    POSIX: fcntl.flock. Windows: msvcrt.locking on byte 0. A live holder is waited for at most
    BE_PROMOTE_LOCK_WAIT seconds (default 10); then the promotion is refused and nothing is written.
    A ".lock" file from the earlier lock-file protocol means a writer of that protocol may be running: refused.
    """

    def __init__(self, path: Path):
        self.path = path.with_name(path.name + ".guard")
        self.legacy = path.with_name(path.name + ".lock")
        self.wait = float(os.environ.get("BE_PROMOTE_LOCK_WAIT", "10"))
        self.fh = None

    @staticmethod
    def _try(fh) -> bool:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                return False
        import fcntl

        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False

    def __enter__(self):
        if self.legacy.exists():
            raise Busy(
                f"legacy lock file {self.legacy.name} is present: a writer of the old lock protocol may be running; "
                "remove it only after confirming no such writer exists"
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a+b")
        end = time.monotonic() + self.wait
        while not self._try(self.fh):
            if time.monotonic() >= end:
                self.fh.close()
                self.fh = None
                raise Busy(
                    f"golden thread is locked by a live writer ({self.path.name})"
                )
            time.sleep(0.02)
        return self

    def __exit__(self, *exc):
        if self.fh is not None:
            if os.name == "nt":
                import msvcrt

                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            self.fh.close()  # closing releases the POSIX lock


def read_gold(p: Path) -> list[dict]:
    """Every record of the golden thread, or ValueError naming the first record that is incomplete or unreadable."""
    if not p.exists():
        return []
    raw = p.read_bytes()
    if raw and not raw.endswith(b"\n"):
        raise ValueError(f"the last record of {p.name} is incomplete (no line end)")
    rows = []
    for n, line in enumerate(raw.decode("utf-8").split("\n")[:-1], 1):
        try:
            rows.append(json.loads(line))
        except ValueError:
            raise ValueError(f"record {n} of {p.name} is not readable JSON") from None
    return rows


def publish(p: Path, line: str) -> None:
    """Old bytes + one record -> temp file -> fsync -> atomic replace. A crash leaves the old file or the new one."""
    tmp = p.with_name(f"{p.name}.tmp.{os.getpid()}")
    old = p.read_bytes() if p.exists() else b""
    # A replaced file keeps its permissions; a new one is readable by its owner only.
    mode = stat.S_IMODE(p.stat().st_mode) if p.exists() else 0o600
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY, 0o600)
    with open(fd, "wb") as fh:
        fh.write(old + line.encode("utf-8"))
        fh.flush()
        os.fsync(fh.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, p)
    if os.name == "posix":
        fd = os.open(p.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def load(p: Path) -> list[dict]:
    return (
        [json.loads(l) for l in p.read_text("utf-8").split("\n") if l.strip()]
        if p.exists()
        else []
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "promote", "show"])
    ap.add_argument("locator", nargs="?")
    ap.add_argument("--grep", default="")
    ap.add_argument("--authority")
    ap.add_argument("--evidence")
    ap.add_argument("--relation")
    ap.add_argument("--reviewed", action="store_true")
    ap.add_argument(
        "--digest",
        help="sha256 (or a prefix of at least 12) of the file version that was reviewed",
    )
    a = ap.parse_args()
    myc = load(MYC)
    try:
        gold = read_gold(GOLD) if a.cmd != "promote" else []
    except ValueError as exc:
        print(f"REFUSED:\n  {exc}; restore it from its last valid copy")
        return 2
    if a.cmd == "list":
        for x in [x for x in myc if a.grep.lower() in x["statement"].lower()][:50]:
            print(
                f"{x['evidence']:16} {x['relation'][:20]:20} {x['statement'][:90]}  [{x['source_locator']}]"
            )
        print(f"mycelium: {len(myc)} candidates; golden thread: {len(gold)} accepted")
        return 0
    if a.cmd == "show":
        for g in gold:
            print(
                f"{g['accepted_on']} {g['relation']:16} {g['statement'][:80]}  by {g['authority']}  ({g['evidence_ref']})"
            )
        print(f"golden thread: {len(gold)} accepted")
        return 0
    cand = next((x for x in myc if x.get("source_locator") == a.locator), None)
    authority, evidence = (a.authority or "").strip(), (a.evidence or "").strip()
    problems = []
    if cand is None:
        problems.append("no mycelium candidate with that source_locator")
    elif missing := [k for k in REQUIRED if k not in cand]:
        problems.append(f"candidate is missing {', '.join(missing)}; regenerate it")
        cand = None
    if not authority:
        problems.append("--authority is required (who accepts this link)")
    if not evidence:
        problems.append("--evidence is required (where the link is written or shown)")
    try:
        reg = registry()
    except ValueError as exc:
        print(f"REFUSED:\n  {REGISTRY.name} cannot be used: {exc}")
        return 2
    if reg is None:
        problems.append(
            f"no promotion registry at {REGISTRY}: the authority cannot be verified (HOLD)"
        )
    elif authority and authority not in reg["authorities"]:
        problems.append(f"authority {authority!r} is not in the promotion registry")
    digest = (a.digest or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{12,64}", digest):
        problems.append(
            "--digest is required: the sha256 (12+ hex) of the file version that was reviewed"
        )
    elif cand and not re.fullmatch(r"[0-9a-f]{64}", str(cand["source_digest"]).lower()):
        problems.append("candidate source_digest is not a sha256; regenerate it")
    elif cand and not str(cand["source_digest"]).lower().startswith(digest):
        problems.append(
            "STALE: the candidate's file version is not the one that was reviewed"
        )
    if cand and cand["evidence"] != "FILE_CONNECTED" and not a.reviewed:
        problems.append(
            f"evidence is {cand['evidence']}: geometry alone needs --reviewed (a person looked at the drawing)"
        )
    relation = a.relation or (cand or {}).get("relation", "DEFER")
    if relation == "DEFER":
        problems.append(
            "relation is DEFER: the authority must give a typed --relation; the tool never invents one"
        )
    elif reg is not None and relation not in reg["relations"]:
        problems.append(f"relation {relation!r} is not in the promotion registry")
    if problems:
        print("REFUSED:\n  " + "\n  ".join(problems))
        return 2
    rec = {
        **{
            k: cand[k]
            for k in (
                "statement",
                "from",
                "to",
                "source_locator",
                "source_digest",
                "evidence",
                "drawn",
                "drawn_direction",
            )
        },
        "level": "golden_thread",
        "relation": relation,
        "authority": authority,
        "evidence_ref": evidence,
        "reviewed": a.reviewed,
        "accepted_on": dt.date.today().isoformat(),
    }
    try:
        with Lock(GOLD):
            for left in GOLD.parent.glob(GOLD.name + ".tmp.*"):
                left.unlink(
                    missing_ok=True
                )  # an interrupted replace; the golden thread itself is untouched
            try:
                current = read_gold(GOLD)
            except ValueError as exc:
                print(
                    f"REFUSED:\n  {exc}; restore it from its last valid copy (nothing written)"
                )
                return 2
            if any(
                g.get("source_locator") == cand["source_locator"]
                and g.get("source_digest") == cand["source_digest"]
                for g in current
            ):
                print("REFUSED:\n  already in the golden thread for this file version")
                return 2
            publish(GOLD, json.dumps(rec, ensure_ascii=False) + "\n")
    except Busy as exc:
        print(f"REFUSED:\n  {exc}; nothing written, try again")
        return 2
    print(f"ACCEPTED into golden thread: {rec['statement'][:90]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
