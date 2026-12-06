#!/usr/bin/env python3
"""Copy (never move) scans from a sleeve-folder archive into originals/<doc-id>/.

Names destination files 01-front.jpg, 02-back.jpg, or NN-page.jpg from the
engine catalog's current_location (and, when needed, the document id).

Dry-run by default; pass --apply to copy. Never overwrites a file that is
already in the destination. Writes a report of copies, unmatched rows, leftover
scans, and ambiguous cases.

Usage (from the nrg folder, or by path):
    python3 scripts/sort_scans.py
    python3 scripts/sort_scans.py --source /path/to/archive --dest /path/to/originals
    python3 scripts/sort_scans.py --apply --report /tmp/sort_scans-report.csv

Defaults:
    source  /home/brian/Desktop/Giles Historical Documents
    dest    /home/brian/Downloads/nrg-gchs/nrg/originals
            (if that folder does not exist, nrg/originals next to this script)
"""
from __future__ import annotations

import argparse
import csv
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
NRG_DIR = SCRIPT_DIR.parent
DEFAULT_SOURCE = Path("/home/brian/Desktop/Giles Historical Documents")
DEFAULT_DEST_PRIMARY = Path("/home/brian/Downloads/nrg-gchs/nrg/originals")
DEFAULT_DEST_FALLBACK = NRG_DIR / "originals"
DEFAULT_CATALOG = NRG_DIR / "catalog" / "catalog.csv"

IMAGE_EXTS = {".jpg", ".jpeg", ".tif", ".tiff", ".png", ".webp"}

# Catalog paths use slightly different top-level folder names than the Drive archive.
PREFIX_ALIASES = [
    ("Civil War Letters 1", "20A Giles County Civil War Letters 1"),
    ("Civil War Letters 2", "20B Giles County Civil War Letters 2"),
    (
        "03 Subsection A Giles County Court Records Box 3a Personal and Professional Obligations",
        "03 Subsection A",
    ),
]

BOX_FOLDERS = {
    "B1": ["01 Giles County Court Records Box 1"],
    "B2": ["02 Giles County Court Records Box 2"],
    "B3A": ["03 Giles County Court Records Box 3"],
    "B3B": [
        "03 Subsection A Giles County Court Records Box 3a Personal and Professional Obligations",
        "03 Subsection A",
    ],
    "B3C": [
        "03 Subsection A Giles County Court Records Box 3a Personal and Professional Obligations",
        "03 Subsection A",
    ],
    "CW1": ["Civil War Letters 1", "20A Giles County Civil War Letters 1"],
    "CW2": ["Civil War Letters 2", "20B Giles County Civil War Letters 2"],
}


def die(msg: str, code: int = 2) -> None:
    print(msg, file=sys.stderr)
    sys.exit(code)


def is_image(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in IMAGE_EXTS


def expand_aliases(rel: str) -> list[str]:
    rel = rel.replace("\\", "/").strip().lstrip("/")
    out = [rel]
    first, *rest = rel.split("/", 1)
    tail = "/" + rest[0] if rest else ""
    for a, b in PREFIX_ALIASES:
        if first == a or first.startswith(a):
            other = b + first[len(a) :]
            out.append(other + tail)
        if first == b or first.startswith(b):
            other = a + first[len(b) :]
            out.append(other + tail)
    # unique, stable
    seen, uniq = set(), []
    for r in out:
        if r not in seen:
            seen.add(r)
            uniq.append(r)
    return uniq


def resolve_under(root: Path, rel: str) -> Path | None:
    """Resolve a relative path under root, with aliases and case-insensitive parts."""
    for cand in expand_aliases(rel):
        p = root / cand
        if p.exists():
            return p
    # Case-insensitive walk
    for cand in expand_aliases(rel):
        cur = root
        ok = True
        for part in Path(cand).parts:
            if not cur.is_dir():
                ok = False
                break
            names = {c.name.lower(): c for c in cur.iterdir()}
            hit = names.get(part.lower())
            if not hit:
                ok = False
                break
            cur = hit
        if ok and cur.exists():
            return cur
    return None


def extract_scan_paths(location: str) -> list[str]:
    """Pull image relative paths out of a (sometimes messy) current_location field."""
    if not location:
        return []
    found = []
    for raw in location.split(";"):
        p = raw.strip()
        p = re.sub(r"^also\s+", "", p, flags=re.I)
        # Skip tokens that are clearly notes, not paths.
        if re.search(
            r"not item-labeled|not individually assigned|individual assignment|"
            r"no filename matches|not a scan",
            p,
            flags=re.I,
        ) and not re.search(r"\.(jpe?g|tiff?|png|webp)\b", p, flags=re.I):
            continue
        m = re.search(r"(.+?\.(?:jpe?g|tiff?|png|webp))\b", p, flags=re.I)
        if not m:
            continue
        path = m.group(1).strip().replace("\\", "/")
        if path not in found:
            found.append(path)
    return found



def sleeve_of_path(rel: str) -> str:
    m = re.search(r"/(Sleeve\s+\d+|CD\s+\d+[^/]*)/", rel, flags=re.I)
    if m:
        return m.group(1)
    parts = Path(rel).parts
    return parts[-2] if len(parts) >= 2 else ""


def collapse_multi_sleeve_paths(paths: list[str]) -> tuple[list[str], str]:
    """If current_location lists the same item number in many sleeves (a known
    catalog issue), keep only the first sleeve mentioned."""
    if len(paths) < 3:
        return paths, ""
    sleeves = []
    for rel in paths:
        s = sleeve_of_path(rel)
        if s and s not in sleeves:
            sleeves.append(s)
    if len(sleeves) <= 1:
        return paths, ""
    first = sleeves[0]
    kept = [rel for rel in paths if sleeve_of_path(rel) == first]
    if not kept:
        return paths, ""
    note = (
        f"current_location listed paths in {len(sleeves)} sleeves; "
        f"used the first ({first}) only"
    )
    return kept, note

def extract_sleeve_folder(location: str, doc_id: str) -> tuple[str | None, str | None]:
    """Best-effort (box-folder prefix, Sleeve NN or CD NN ...) from location or id."""
    loc = location or ""
    m = re.search(
        r"(?:^|;|\balso\s+)(\d{2}[^/;]*?|Civil War Letters \d|20[AB] [^/;]+)/"
        r"(Sleeve\s+\d+|CD\s+\d+[^/;]*)",
        loc,
        flags=re.I,
    )
    if m:
        return m.group(1).strip(), m.group(2).strip()
    parsed = parse_doc_id(doc_id)
    if not parsed:
        return None, None
    series, sleeve, _item = parsed
    folders = BOX_FOLDERS.get(series) or []
    prefix = folders[0] if folders else None
    sleeve_name = f"Sleeve {sleeve:02d}" if sleeve is not None else None
    return prefix, sleeve_name


def parse_doc_id(doc_id: str):
    """Return (series, sleeve_or_None, item_or_None)."""
    m = re.match(r"^B1-S(\d+)-I(\d+)$", doc_id)
    if m:
        return "B1", int(m.group(1)), int(m.group(2))
    m = re.match(r"^B2-I(\d+)$", doc_id)
    if m:
        return "B2", None, int(m.group(1))
    m = re.match(r"^B3([ABC])-I(\d+)$", doc_id)
    if m:
        return "B3" + m.group(1), None, int(m.group(2))
    m = re.match(r"^CW([12])-(\d+)$", doc_id)
    if m:
        return "CW" + m.group(1), None, int(m.group(2))
    return None


def list_images(folder: Path) -> list[Path]:
    if not folder or not folder.is_dir():
        return []
    return sorted((p for p in folder.iterdir() if is_image(p)), key=lambda p: p.name.lower())


def item_filename_match(name: str, item: int) -> bool:
    """True if the filename belongs to this item number (not item 10 when item is 1)."""
    n = name.lower()
    # "Item 1", "item 1a", "item 1 front", "sleeve 09 item 1 page 1"
    if re.search(rf"(?:^|[^0-9])item\s*0*{item}(?:[a-d])?(?:[^0-9]|$)", n):
        return True
    # "1 f.jpg", "1 b.jpg", "2 back.jpg" (item number at start)
    if re.search(rf"^{item}(?:\s*|[._-])(?:f|b|front|back)\b", n):
        return True
    return False


def classify_role(name: str) -> str:
    n = name.lower()
    if re.search(r"\benvelope\b", n):
        return "page"
    if re.search(r"\boutside\b|\bback\b|(?:^|[\s._-])b(?:\s|\.|$)", n) and not re.search(
        r"\bfront\b|\binside\b", n
    ):
        # "1 b.jpg", "item 2 back", "Item 1b ... (Outside)"
        return "back"
    if re.search(r"\binside\b", n) and not re.search(r"\bfront\b", n):
        return "inside"
    if re.search(r"\bfront\b|(?:^|[\s._-])f(?:\s|\.|$)", n):
        return "front"
    if re.search(r"item\s*\d+b\b", n) or re.search(r"\(outside\)", n):
        return "back"
    if re.search(r"item\s*\d+a\b", n) or re.search(r"\(inside\)", n):
        return "front"
    return "page"


def dest_filenames(sources: list[Path]) -> list[tuple[Path, str, str]]:
    """Map source files to destination filenames and roles, in order."""
    tagged = [(p, classify_role(p.name)) for p in sources]

    def page_key(p: Path):
        m = re.search(r"page\s*(\d+)", p.name, flags=re.I)
        return (int(m.group(1)) if m else 10_000, p.name.lower())

    fronts = [t for t in tagged if t[1] == "front"]
    insides = [(p, "page") for p, r in tagged if r == "inside"]
    # An "inside" scan is the front when no other front is labeled.
    if insides and not fronts:
        fronts, insides = [(insides[0][0], "front")] + [(p, "front") for p, _ in insides[1:]], []
        fronts = fronts[:1]
        insides = [(p, "page") for p, r in tagged if r == "inside"][1:]
    backs = [t for t in tagged if t[1] == "back"]
    pages = sorted([t for t in tagged if t[1] == "page"] + insides, key=lambda t: page_key(t[0]))

    # A single unlabeled file is treated as the front.
    if len(tagged) == 1 and tagged[0][1] == "page":
        fronts, pages = [(tagged[0][0], "front")], []

    # Exactly two unlabeled pages stay pages (two sides of a letter without labels).
    ordered: list[tuple[Path, str]] = []
    ordered.extend(sorted(fronts, key=lambda t: page_key(t[0])))
    ordered.extend(sorted(backs, key=lambda t: page_key(t[0])))
    ordered.extend(pages)

    # Dedup while keeping order
    seen, uniq = set(), []
    for p, role in ordered:
        if p in seen:
            continue
        seen.add(p)
        uniq.append((p, role))

    out = []
    for i, (p, role) in enumerate(uniq, 1):
        ext = p.suffix.lower()
        if ext == ".jpeg":
            ext = ".jpg"
        if role == "front":
            fn = f"{i:02d}-front{ext}"
        elif role == "back":
            fn = f"{i:02d}-back{ext}"
        else:
            fn = f"{i:02d}-page{ext}"
        out.append((p, fn, role))
    return out


def index_source_images(root: Path) -> list[Path]:
    return sorted((p for p in root.rglob("*") if is_image(p)), key=lambda p: p.as_posix().lower())


def sleeve_dirs_for(root: Path, prefix: str | None, sleeve: str | None) -> list[Path]:
    if not prefix or not sleeve:
        return []
    found = []
    for rel in expand_aliases(f"{prefix}/{sleeve}"):
        p = resolve_under(root, rel)
        if p and p.is_dir() and p not in found:
            found.append(p)
    return found


def collect_for_row(row: dict, root: Path) -> tuple[list[Path], str]:
    """Return (source files, note). note is 'ok', 'ambiguous', or a reason."""
    loc = row.get("current_location") or ""
    doc_id = row.get("id") or ""
    explicit = extract_scan_paths(loc)
    collapse_note = ""
    if explicit:
        explicit, collapse_note = collapse_multi_sleeve_paths(explicit)
    resolved, missing = [], []
    for rel in explicit:
        hit = resolve_under(root, rel)
        if hit and is_image(hit):
            if hit not in resolved:
                resolved.append(hit)
        else:
            missing.append(rel)

    if resolved and not missing:
        return resolved, ("ok" if not collapse_note else collapse_note)
    if resolved and missing:
        note = "partial: missing " + "; ".join(missing)
        if collapse_note:
            note = collapse_note + "; " + note
        return resolved, note

    # Fall back to sleeve + item matching when explicit paths failed.
    prefix, sleeve = extract_sleeve_folder(loc, doc_id)
    parsed = parse_doc_id(doc_id)
    item = parsed[2] if parsed else None
    dirs = sleeve_dirs_for(root, prefix, sleeve)
    if not dirs and parsed:
        for pref in BOX_FOLDERS.get(parsed[0] or "", []):
            if parsed[1] is not None:
                dirs.extend(sleeve_dirs_for(root, pref, f"Sleeve {parsed[1]:02d}"))
            elif sleeve:
                dirs.extend(sleeve_dirs_for(root, pref, sleeve))

    if not dirs:
        if explicit:
            return [], "paths listed but not found under the source folder"
        if loc.strip():
            return [], "could not resolve a sleeve folder from current_location"
        return [], "no current_location and no sleeve/item path"

    images = []
    for d in dirs:
        for p in list_images(d):
            if p not in images:
                images.append(p)

    if item is not None:
        matches = [p for p in images if item_filename_match(p.name, item)]
        if matches:
            return matches, "ok" if not missing else "matched by item number after missing paths"
        # Unnumbered images (image00001.jpg) in a sleeve: leave for the caller
        # to decide if this is the only row for that sleeve.
        unlabeled = [p for p in images if re.match(r"image\d+", p.name, flags=re.I)]
        labeled = [p for p in images if p not in unlabeled]
        if unlabeled and not matches:
            return unlabeled, "ambiguous: unnumbered images in sleeve"
        if labeled and not matches:
            return [], "no filename in the sleeve folder matches this item"
        return [], "sleeve folder is empty"

    if images:
        return images, "ok"
    return [], "sleeve folder is empty"


def read_catalog(path: Path) -> list[dict]:
    if not path.is_file():
        die(f"Catalog not found: {path}")
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_report(path: Path, rows: list[dict]) -> None:
    fields = ["kind", "doc_id", "source", "dest", "note"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Copy scans from a sleeve-folder archive into originals/<doc-id>/ (dry-run by default)."
    )
    ap.add_argument("--source", type=Path, default=None, help="Root of the sleeve-folder archive.")
    ap.add_argument("--dest", type=Path, default=None, help="originals/ folder to copy into.")
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG, help="Engine catalog CSV.")
    ap.add_argument("--report", type=Path, default=None, help="CSV report path.")
    ap.add_argument("--apply", action="store_true", help="Copy files. Without this flag, only a dry run is done.")
    args = ap.parse_args(argv)

    source = args.source or DEFAULT_SOURCE
    if not source.is_dir():
        if args.source:
            die(f"Source folder not found: {source}")
        die(
            f"Default source not found: {DEFAULT_SOURCE}\n"
            "Pass --source /path/to/Giles Historical Documents"
        )

    if args.dest:
        dest_root = args.dest
    elif DEFAULT_DEST_PRIMARY.is_dir():
        dest_root = DEFAULT_DEST_PRIMARY
    else:
        dest_root = DEFAULT_DEST_FALLBACK

    report_path = args.report or Path("sort_scans-report.csv")

    catalog = read_catalog(args.catalog)
    source_files = index_source_images(source)
    report: list[dict] = []
    assigned: dict[Path, list[str]] = defaultdict(list)
    plans: dict[str, list[tuple[Path, str, str]]] = {}
    ambiguous_docs = []

    for row in catalog:
        doc_id = row.get("id") or ""
        files, note = collect_for_row(row, source)
        if note.startswith("ambiguous"):
            ambiguous_docs.append((doc_id, files, note))
            # Do not auto-copy unnumbered images shared by a sleeve until unique.
            for p in files:
                assigned[p].append(doc_id)
            report.append({
                "kind": "ambiguous",
                "doc_id": doc_id,
                "source": "; ".join(str(p.relative_to(source)) for p in files),
                "dest": "",
                "note": note,
            })
            continue
        if not files:
            report.append({
                "kind": "unmatched_catalog",
                "doc_id": doc_id,
                "source": "",
                "dest": "",
                "note": note,
            })
            continue
        mapping = dest_filenames(files)
        plans[doc_id] = mapping
        for p, fn, role in mapping:
            assigned[p].append(doc_id)

    # If unnumbered images in a sleeve belong to exactly one catalog row, assign them.
    still_ambiguous = []
    for doc_id, files, note in ambiguous_docs:
        if "unnumbered" not in note:
            still_ambiguous.append((doc_id, files, note))
            continue
        owners = set()
        for f in files:
            owners.update(assigned.get(f, []))
        if len(owners) == 1 and files:
            plans[doc_id] = dest_filenames(files)
            # rewrite the earlier ambiguous report row
            report[:] = [
                r for r in report
                if not (r["kind"] == "ambiguous" and r["doc_id"] == doc_id and "unnumbered" in r.get("note", ""))
            ]
            report.append({
                "kind": "note",
                "doc_id": doc_id,
                "source": "; ".join(str(f.relative_to(source)) for f in files),
                "dest": "",
                "note": "unnumbered images assigned because this is the only catalog row for the sleeve",
            })
        else:
            still_ambiguous.append((doc_id, files, note))
    ambiguous_docs = still_ambiguous

    # A source file claimed by more than one document is ambiguous.
    conflicts = {p: ids for p, ids in assigned.items() if len(set(ids)) > 1}
    for p, ids in conflicts.items():
        rel = str(p.relative_to(source))
        # Drop those files from plans
        for doc_id in list(plans):
            kept = [t for t in plans[doc_id] if t[0] != p]
            if len(kept) != len(plans[doc_id]):
                plans[doc_id] = kept
                if not kept:
                    report.append({
                        "kind": "ambiguous",
                        "doc_id": doc_id,
                        "source": rel,
                        "dest": "",
                        "note": "same scan is listed for more than one document: " + ", ".join(sorted(set(ids))),
                    })
        report.append({
            "kind": "ambiguous",
            "doc_id": ", ".join(sorted(set(ids))),
            "source": rel,
            "dest": "",
            "note": "same scan is listed for more than one document",
        })

    would_copy = skipped = copied = 0
    for doc_id, mapping in plans.items():
        dest_dir = dest_root / doc_id
        for src, fn, role in mapping:
            dest = dest_dir / fn
            rel_src = str(src.relative_to(source))
            if dest.exists():
                skipped += 1
                report.append({
                    "kind": "skipped_exists",
                    "doc_id": doc_id,
                    "source": rel_src,
                    "dest": str(dest),
                    "note": "destination already exists; not overwritten",
                })
                continue
            if args.apply:
                dest_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                copied += 1
                kind = "copied"
            else:
                would_copy += 1
                kind = "would_copy"
            report.append({
                "kind": kind,
                "doc_id": doc_id,
                "source": rel_src,
                "dest": str(Path(doc_id) / fn),
                "note": role,
            })

    assigned_unique = {p for p, ids in assigned.items() if len(set(ids)) == 1 and p in {t[0] for mid, ts in plans.items() for t in ts}}
    # leftovers: source images not used by any successful plan (and not inventory/metadata)
    leftover = []
    skip_bits = ("inventory", "metadata", "finding aid", "first inventory")
    for p in source_files:
        rel = p.relative_to(source).as_posix()
        if any(s in rel.lower() for s in skip_bits):
            continue
        if p not in assigned:
            leftover.append(p)
            report.append({
                "kind": "unmatched_scan",
                "doc_id": "",
                "source": str(p.relative_to(source)),
                "dest": "",
                "note": "not matched to a catalog row",
            })

    write_report(report_path, report)

    n_docs = len(catalog)
    n_with_files = sum(1 for mid, ts in plans.items() if ts)
    n_unmatched_docs = sum(1 for r in report if r["kind"] == "unmatched_catalog")
    n_ambiguous_docs = len({r["doc_id"] for r in report if r["kind"] == "ambiguous" and r["doc_id"] and "," not in r["doc_id"]})
    usable_scans = [p for p in source_files if not any(s in p.relative_to(source).as_posix().lower() for s in skip_bits)]
    n_scans = len(usable_scans)
    n_scans_assigned = sum(1 for p in usable_scans if p in assigned and len(set(assigned[p])) == 1 and p in {t[0] for ts in plans.values() for t in ts})

    mode = "APPLY" if args.apply else "DRY RUN"
    print(f"[{mode}] source: {source}")
    print(f"[{mode}] dest:   {dest_root}")
    print(f"[{mode}] catalog: {args.catalog} ({n_docs} rows)")
    print(f"[{mode}] source images (excluding inventory/metadata): {n_scans}")
    print(f"Catalog rows with at least one planned scan: {n_with_files}/{n_docs} ({(n_with_files / n_docs * 100) if n_docs else 0:.1f}%)")
    print(f"Source scans uniquely assigned: {n_scans_assigned}/{n_scans} ({(n_scans_assigned / n_scans * 100) if n_scans else 0:.1f}%)")
    print(f"Unmatched catalog rows: {n_unmatched_docs}")
    print(f"Ambiguous cases (rows in report): {sum(1 for r in report if r['kind']=='ambiguous')}")
    print(f"Leftover unmatched scans: {len(leftover)}")
    if args.apply:
        print(f"Copied: {copied}; skipped (already present): {skipped}")
    else:
        print(f"Would copy: {would_copy}; would skip (already present): {skipped}")
    print(f"Report: {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
