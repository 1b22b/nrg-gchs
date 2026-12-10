#!/usr/bin/env python3
"""Tidy scan-map.csv after a spreadsheet (OpenOffice) re-save, and rebuild single viewer pages.

1) Fix the formatting OpenOffice breaks in nrg/catalog/scan-map.csv:
   - puts the leading zero back on sleeve numbers 1-9 (4 -> 04)
   - rejoins notes that were split at semicolons into extra columns (with ";")
   - removes the extra empty columns at the end of each row
   - saves with Windows (CRLF) line endings
   Nothing else is changed: your own edits (new files, back rows, notes) are kept.

2) Optionally rebuild only the viewer pages you name (never the whole site):
   --rebuild-pages B1-S04-I04 B1-S04-I05
   Each page is rebuilt from nrg/catalog/catalog.csv. Its scans come from the scan-map
   rows for that ID (rows with include "no", such as duplicate scans, are left out),
   using the web copies already in doc-viewer/images, or making them from
   nrg/originals/<ID>/ when the full-size scan is there. The Previous/Next links on
   the page are kept as they are. The matching entries in doc-viewer/search-index.json
   get their thumbnail updated.

Usage (from the repository's top folder):
    python3 nrg/scripts/scan_map_update.py                  # check only; changes nothing
    python3 nrg/scripts/scan_map_update.py --fix            # tidy scan-map.csv in place
    python3 nrg/scripts/scan_map_update.py --rebuild-pages B1-S04-I04 B1-S04-I05
    python3 nrg/scripts/scan_map_update.py --fix --rebuild-pages B1-S04-I04

Uses only the Python standard library for the tidy-up. Rebuilding pages needs Pillow
(same as scripts/build.py). Works with Python 3.6.
"""

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
NRG_DIR = SCRIPT_DIR.parent
REPO_DIR = NRG_DIR.parent

DEFAULT_SCAN_MAP = NRG_DIR / "catalog" / "scan-map.csv"
DEFAULT_CATALOG = NRG_DIR / "catalog" / "catalog.csv"
DEFAULT_VIEWER = REPO_DIR / "doc-viewer"
DEFAULT_SITE_CONFIG = REPO_DIR / "gchs" / "settings" / "site.json"


# ---------------------------------------------------------------- tidy scan-map

def read_csv_bytes(path):
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    return raw, rows


def tidy_rows(rows):
    """Return (new_rows, report). Keeps the 16 named columns of the header."""
    if not rows:
        return rows, {}
    header = rows[0]
    if "notes" not in header:
        sys.exit("The header has no 'notes' column; stopping so nothing is damaged.")
    ncols = header.index("notes") + 1
    sleeve_i = header.index("sleeve") if "sleeve" in header else None

    report = {"extra_columns_removed": 0, "notes_rejoined": 0, "sleeve_zeros_restored": 0}
    extra_headers = [h for h in header[ncols:] if h.strip()]
    if extra_headers:
        sys.exit("Columns after 'notes' have names {0}; stopping so nothing is lost.".format(extra_headers))
    report["extra_columns_removed"] = len(header) - ncols

    out = [header[:ncols]]
    for row in rows[1:]:
        row = list(row)
        if len(row) < ncols:
            row += [""] * (ncols - len(row))
        extras = row[ncols:]
        while extras and extras[-1] == "":
            extras.pop()
        if extras:
            row[ncols - 1] = ";".join([row[ncols - 1]] + extras)
            report["notes_rejoined"] += 1
        row = row[:ncols]
        if sleeve_i is not None:
            s = row[sleeve_i]
            if s.isdigit() and len(s) == 1:
                row[sleeve_i] = s.zfill(2)
                report["sleeve_zeros_restored"] += 1
        out.append(row)
    return out, report


def rows_to_bytes(rows):
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\r\n").writerows(rows)
    return buf.getvalue().encode("utf-8")


def tidy_scan_map(path, fix):
    raw, rows = read_csv_bytes(path)
    new_rows, report = tidy_rows(rows)
    new = rows_to_bytes(new_rows)
    lf_only = raw.count(b"\n") - raw.count(b"\r\n")
    print("Scan map: {0}".format(path))
    print("  extra columns at end of rows: {0}".format(report["extra_columns_removed"]))
    print("  notes split into extra columns (rejoined with ';'): {0}".format(report["notes_rejoined"]))
    print("  sleeve numbers missing a leading zero: {0}".format(report["sleeve_zeros_restored"]))
    print("  lines without Windows (CRLF) endings: {0}".format(lf_only))
    if new == raw:
        print("  Already tidy. No change.")
        return False
    if fix:
        path.write_bytes(new)
        print("  Fixed and saved.")
    else:
        print("  Would be fixed. Run again with --fix to save.")
    return True


# ---------------------------------------------------------------- rebuild pages

def load_scan_map(path):
    _, rows = read_csv_bytes(path)
    header = rows[0]
    ncols = header.index("notes") + 1
    by_id = {}
    for row in rows[1:]:
        rec = dict(zip(header[:ncols], row[:ncols]))
        by_id.setdefault(rec.get("catalog_id", ""), []).append(rec)
    return by_id


def page_nav(page_path):
    """Previous/next IDs from an existing page, so its links stay the same."""
    if not page_path.exists():
        return None
    s = page_path.read_text(encoding="utf-8")
    m = re.search(r'<div class="docnav".*?</div>', s, re.S)
    nav = m.group(0) if m else ""
    prev = re.search(r'rel="prev" href="([^"]+)\.html"', nav)
    nxt = re.search(r'rel="next" href="([^"]+)\.html"', nav)
    return (prev.group(1) if prev else "", nxt.group(1) if nxt else "")


def label_for(role, i):
    if role == "front":
        return "Front"
    if role == "back":
        return "Back"
    return "Page {0}".format(i)


def images_for(doc_id, scan_rows, build, viewer):
    """Web image list for one document, from its scan-map rows."""
    web_list = []
    site = build.site_cfg()
    long_side = int(site.get("long_side_px") or 2400)
    thumb_side = int(site.get("thumb_long_px") or 320)
    jq = int(site.get("jpeg_quality") or 85)
    i = 0
    for rec in scan_rows:
        if (rec.get("include") or "").strip().lower() == "no":
            continue
        web_name = (rec.get("web_name") or "").strip()
        if not web_name:
            continue
        i += 1
        role = (rec.get("side") or "").strip() or "page"
        stem = Path(web_name).stem
        fname = "{0}-{1}.jpg".format(doc_id, stem)
        dest_web = viewer / "images" / "web" / fname
        dest_th = viewer / "images" / "thumbs" / fname
        original = NRG_DIR / "originals" / doc_id / web_name
        if original.exists() and build.needs_rebuild(original, dest_web):
            with build.Image.open(original) as im:
                build.save_resized(im, dest_web, long_side, jq, "JPEG")
            with build.Image.open(original) as im:
                build.save_resized(im, dest_th, thumb_side, 80, "JPEG")
            print("    made web copy from originals: {0}".format(fname))
        elif not dest_web.exists():
            print("    MISSING image: {0} (no web copy and no original at {1})".format(fname, original))
            continue
        if original.exists() and build.needs_rebuild(original, dest_th):
            with build.Image.open(original) as im:
                build.save_resized(im, dest_th, thumb_side, 80, "JPEG")
        try:
            with build.Image.open(dest_th) as th:
                tw, th_h = th.size
        except Exception:
            tw, th_h = 0, 0
        label = label_for(role, i)
        web_list.append({
            "role": role,
            "src": "images/web/" + fname,
            "thumb": "images/thumbs/" + fname,
            "thumb_w": tw,
            "thumb_h": th_h,
            "alt": "{0} {1}".format(doc_id, label),
            "label": label,
        })
    return web_list


def rebuild_pages(ids, scan_map, catalog, viewer, site_config):
    sys.path.insert(0, str(SCRIPT_DIR))
    import build  # nrg/scripts/build.py
    build.SITE_JSON = site_config.resolve()
    build.DIST = viewer.resolve()

    rows = build.read_catalog(catalog)
    by_id = {r["id"]: r for r in rows}
    order = [r["id"] for r in rows]
    scan_by_id = load_scan_map(scan_map)
    site = build.site_cfg()
    entries = build.glossary()

    index_updates = {}
    for doc_id in ids:
        if doc_id not in by_id:
            print("  {0}: not in catalog.csv, skipped".format(doc_id))
            continue
        row = by_id[doc_id]
        page = viewer / "docs" / (doc_id + ".html")
        print("  {0}:".format(doc_id))
        web_images = images_for(doc_id, scan_by_id.get(doc_id, []), build, viewer)
        nav = page_nav(page)
        if nav is None:
            k = order.index(doc_id)
            nav = (order[k - 1] if k else "", order[k + 1] if k + 1 < len(order) else "")
        html = build.render_document(row, web_images, site, entries, nav[0], nav[1])
        old = page.read_text(encoding="utf-8") if page.exists() else None
        if old == html:
            print("    page unchanged ({0} scan(s))".format(len(web_images)))
        else:
            page.write_text(html, encoding="utf-8")
            print("    page written ({0} scan(s))".format(len(web_images)))
        index_updates[doc_id] = web_images

    index_path = viewer / "search-index.json"
    if index_updates and index_path.exists():
        data = json.loads(index_path.read_text(encoding="utf-8"))
        changed = 0
        for d in data.get("documents", []):
            imgs = index_updates.get(d.get("id"))
            if imgs is None:
                continue
            thumb = imgs[0]["thumb"] if imgs else ""
            tw = (imgs[0].get("thumb_w") or 0) if imgs else 0
            thh = (imgs[0].get("thumb_h") or 0) if imgs else 0
            if (d.get("thumb"), d.get("thumb_w"), d.get("thumb_h")) != (thumb, tw, thh):
                d["thumb"], d["thumb_w"], d["thumb_h"] = thumb, tw, thh
                changed += 1
        if changed:
            index_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        print("  search-index.json: {0} thumbnail entr{1} updated".format(changed, "y" if changed == 1 else "ies"))


def main():
    ap = argparse.ArgumentParser(description="Tidy scan-map.csv after OpenOffice, and rebuild single viewer pages.")
    ap.add_argument("--fix", action="store_true", help="Save the tidied scan-map.csv (default: only report)")
    ap.add_argument("--rebuild-pages", nargs="+", metavar="ID", default=[],
                    help="Catalog IDs whose viewer pages should be rebuilt, e.g. B1-S04-I04")
    ap.add_argument("--scan-map", default=str(DEFAULT_SCAN_MAP))
    ap.add_argument("--catalog", default=str(DEFAULT_CATALOG))
    ap.add_argument("--viewer", default=str(DEFAULT_VIEWER))
    ap.add_argument("--site-config", default=str(DEFAULT_SITE_CONFIG))
    args = ap.parse_args()

    tidy_scan_map(Path(args.scan_map), args.fix)
    if args.rebuild_pages:
        print("Rebuilding {0} page(s) in {1}:".format(len(args.rebuild_pages), args.viewer))
        rebuild_pages(args.rebuild_pages, Path(args.scan_map), Path(args.catalog),
                      Path(args.viewer), Path(args.site_config))


if __name__ == "__main__":
    main()
