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
   using the web copies already in doc-viewer/images. Pages are ordered by
   page_order and labeled from the side column (Front, Back, Inside, Page N).
   If page_order/side changed but web_name still has the old name (for example
   01-front.jpg on a row that is now the back), the page is not rebuilt and a
   message says so, so the wrong image is never shown under a new label.
   Full-size scans in nrg/originals/<ID>/ are used only with --from-originals,
   and only for an ID whose page has no scans online yet. The Previous/Next links on
   the page are kept as they are. The matching entries in doc-viewer/search-index.json
   get their thumbnail updated.

3) Check or prefill the order of a document's scans:
   --suggest-order B1-S26-I02
   Prints the page_order / side / web_name that sort_scans.py gives each source_file
   (it reads the file names: "front" first, then "back", then the other pages) and marks
   rows whose values differ. Never list or number scans alphabetically: "back" sorts
   before "front" and would give the back scan page_order 1 (the cause of the Dec 2026
   mis-pairing of images with source files). prefill_rows() is the function to use when
   creating rows for a new document.
   With --from-originals the full-size scan for a row is looked up by the name sort_scans.py
   gave that source_file in nrg/originals/<ID>/, not by the row's web_name.

4) Replace the scans of a few documents with the files their scan-map rows name:
   --replace-from-source "<folder with the source scans>" B2-I035 B2-I036
   Copies each included row's source_file into nrg/originals/<ID>/<web_name>, overwriting
   the old copy; removes files in nrg/originals/<ID>/ and in the web and thumbnail folders
   that no row uses; regenerates the web and thumbnail images; rebuilds just those pages
   and their search-index entries. If any source file is missing, nothing is changed.
   Other IDs are never touched and the whole site is never rebuilt.

Usage (from the repository's top folder):
    python3 nrg/scripts/scan_map_update.py                  # check only; changes nothing
    python3 nrg/scripts/scan_map_update.py --fix            # tidy scan-map.csv in place
    python3 nrg/scripts/scan_map_update.py --rebuild-pages B1-S04-I04 B1-S04-I05
    python3 nrg/scripts/scan_map_update.py --fix --rebuild-pages B1-S04-I04
    python3 nrg/scripts/scan_map_update.py --rebuild-pages B1-S13-I01 --from-originals
    python3 nrg/scripts/scan_map_update.py --suggest-order B1-S26-I02    # read-only
    python3 nrg/scripts/scan_map_update.py --replace-from-source "<folder>" B2-I035 B2-I036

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


# ------------------------------------------- order and names as sort_scans.py gives them

def _sort_scans():
    sys.path.insert(0, str(SCRIPT_DIR))
    import sort_scans  # nrg/scripts/sort_scans.py
    return sort_scans


def prefill_rows(source_files):
    """page_order / side / web_name for one document's source file names.

    Uses sort_scans.dest_filenames (classify_role): front first, then back(s), then other
    pages, never alphabetical. Returns a list of dicts in page order.
    """
    ss = _sort_scans()
    out = []
    for i, (p, fname, role) in enumerate(ss.dest_filenames([Path(n) for n in source_files]), 1):
        out.append({"source_file": p.name, "page_order": str(i), "side": role, "web_name": fname})
    return out


def originals_names(scan_rows):
    """{source_file: file name sort_scans.py gave it in nrg/originals/<ID>/}."""
    names = [(r.get("source_file") or "").strip() for r in scan_rows]
    names = [n for n in names if n]
    if not names:
        return {}
    return {r["source_file"]: r["web_name"] for r in prefill_rows(names)}


def suggest_order(ids, scan_by_id):
    for doc_id in ids:
        rows = scan_by_id.get(doc_id, [])
        names = [(r.get("source_file") or "").strip() for r in rows if (r.get("source_file") or "").strip()]
        print("  {0}:".format(doc_id))
        if not names:
            print("    no source files in the scan map")
            continue
        have = {}
        for r in rows:
            if (r.get("include") or "").strip().lower() != "no":
                have[(r.get("source_file") or "").strip()] = (
                    (r.get("page_order") or "").strip(), (r.get("side") or "").strip(), (r.get("web_name") or "").strip())
        for r in prefill_rows(names):
            cur = have.get(r["source_file"])
            flag = ""
            if cur is None:
                flag = "  (row not included)"
            elif cur[:2] != (r["page_order"], r["side"]):
                flag = "  <- map has {0}/{1}".format(cur[0], cur[1] or "-")
            print("    {0}  {1}/{2}  {3}{4}".format(r["source_file"], r["page_order"], r["side"], r["web_name"], flag))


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


def label_for(role, i, inside_count=1, inside_no=1):
    if role == "front":
        return "Front"
    if role == "back":
        return "Back"
    if role == "inside":
        if inside_count > 1:
            return "Inside {0}".format(inside_no)
        return "Inside"
    if role == "envelope":
        return "Envelope"
    return "Page {0}".format(i)


def role_of_web_name(web_name):
    """'02-back.jpg' -> 'back'; '01.jpg' -> '' (no role in the name)."""
    stem = Path(web_name).stem
    m = re.match(r"^\d+-(.+)$", stem)
    return m.group(1).lower() if m else ""


def images_for(doc_id, scan_rows, build, viewer, from_originals=False):
    """Web image list for one document, from its scan-map rows, ordered by page_order.

    Returns (web_list, problems). If problems is not empty the page must not be rebuilt.
    """
    web_list = []
    problems = []
    site = build.site_cfg()
    long_side = int(site.get("long_side_px") or 2400)
    thumb_side = int(site.get("thumb_long_px") or 320)
    jq = int(site.get("jpeg_quality") or 85)

    orig_names = originals_names(scan_rows) if from_originals else {}
    rows = []
    for pos, rec in enumerate(scan_rows):
        if (rec.get("include") or "").strip().lower() == "no":
            continue
        web_name = (rec.get("web_name") or "").strip()
        if not web_name:
            continue
        po = (rec.get("page_order") or "").strip()
        rows.append((int(po) if po.isdigit() else None, pos, rec, web_name))

    if rows and all(r[0] is not None for r in rows):
        orders = sorted(r[0] for r in rows)
        if orders != list(range(1, len(rows) + 1)):
            problems.append("page_order values are {0}, not 1..{1}".format(orders, len(rows)))
        rows.sort(key=lambda r: (r[0], r[1]))
    elif any(r[0] is not None for r in rows):
        problems.append("some rows have a page_order and some do not")

    inside_count = sum(1 for r in rows if (r[2].get("side") or "").strip() == "inside")
    inside_no = 0
    for i, (po, pos, rec, web_name) in enumerate(rows, 1):
        role = (rec.get("side") or "").strip() or "page"
        named = role_of_web_name(web_name)
        if named and named != role:
            problems.append("{0} ({1}) is side '{2}' but web_name is {3}".format(
                rec.get("source_file") or "?", "page_order " + str(po) if po else "no page_order", role, web_name))
        stem = Path(web_name).stem
        fname = "{0}-{1}.jpg".format(doc_id, stem)
        dest_web = viewer / "images" / "web" / fname
        dest_th = viewer / "images" / "thumbs" / fname
        # sort_scans.py named the copy from the file name, so look it up by source_file
        original = NRG_DIR / "originals" / doc_id / orig_names.get((rec.get("source_file") or "").strip(), web_name)
        if not dest_web.exists():
            if from_originals and original.exists():
                with build.Image.open(original) as im:
                    build.save_resized(im, dest_web, long_side, jq, "JPEG")
                with build.Image.open(original) as im:
                    build.save_resized(im, dest_th, thumb_side, 80, "JPEG")
                print("    made web copy from originals: {0}".format(fname))
            else:
                problems.append("no web copy {0}{1}".format(
                    fname, " (full-size scan exists; use --from-originals to publish it)" if original.exists() else ""))
                continue
        if not dest_th.exists():
            with build.Image.open(dest_web) as im:
                build.save_resized(im, dest_th, thumb_side, 80, "JPEG")
        try:
            with build.Image.open(dest_th) as th:
                tw, th_h = th.size
        except Exception:
            tw, th_h = 0, 0
        if role == "inside":
            inside_no += 1
        label = label_for(role, i, inside_count, inside_no)
        web_list.append({
            "role": role,
            "src": "images/web/" + fname,
            "thumb": "images/thumbs/" + fname,
            "thumb_w": tw,
            "thumb_h": th_h,
            "alt": "{0} {1}".format(doc_id, label),
            "label": label,
        })
    return web_list, problems


def rebuild_pages(ids, scan_map, catalog, viewer, site_config, from_originals=False):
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
        had_scans = page.exists() and 'placeholder-scan" id="viewer"' not in page.read_text(encoding="utf-8")
        web_images, problems = images_for(doc_id, scan_by_id.get(doc_id, []), build, viewer,
                                          from_originals and not had_scans)
        if from_originals and had_scans:
            print("    (--from-originals ignored: this page already has scans online)")
        if problems:
            print("    NOT rebuilt:")
            for pr in problems:
                print("      - " + pr)
            continue
        if had_scans and not web_images:
            print("    NOT rebuilt: the scan map lists no images, but the page has scans online")
            continue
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

    if index_updates and site.get("theme") == "gchs":
        build.copy_favicon(site)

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


# ------------------------------------------ replace scans of a few IDs from a source folder

def replace_from_source(folder, ids, scan_map, catalog, viewer, site_config):
    """Replace the scans of the listed IDs with the files named in their scan-map rows.

    For each ID: copy each included row's source_file from folder to
    nrg/originals/<ID>/<web_name> (overwriting), remove files in originals/<ID>/ and in
    the web and thumbnail folders that belong to no row, regenerate the web and thumbnail
    images, and rebuild the viewer page and its search-index entry. Nothing is changed
    until every listed ID has passed its checks. Returns 0 on success, 1 on refusal.
    """
    import shutil
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        print("REFUSED: source folder not found: {0}".format(folder))
        return 1
    by_id = load_scan_map(Path(scan_map))
    listing = dict((p.name.lower(), p) for p in folder.iterdir() if p.is_file())
    plans = []
    errors = []
    seen = []
    for doc_id in ids:
        if doc_id in seen:
            continue
        seen.append(doc_id)
        rows = by_id.get(doc_id)
        if not rows:
            errors.append("{0}: no rows in the scan map".format(doc_id))
            continue
        want = []
        for rec in rows:
            if (rec.get("include") or "").strip().lower() == "no":
                continue
            src_name = (rec.get("source_file") or "").strip()
            web_name = (rec.get("web_name") or "").strip()
            po = (rec.get("page_order") or "").strip()
            side = (rec.get("side") or "").strip()
            if not src_name:
                errors.append("{0}: a row has no source_file".format(doc_id))
                continue
            if not web_name:
                errors.append("{0}: row '{1}' has no web_name; fill in web_name, include and status first".format(doc_id, src_name))
                continue
            if po.isdigit() and web_name != "{0:02d}-{1}.jpg".format(int(po), side or "page"):
                errors.append("{0}: row '{1}' is page_order {2}, side '{3}', but web_name is {4}".format(
                    doc_id, src_name, po, side, web_name))
                continue
            src = folder / src_name
            if not src.is_file():
                src = listing.get(src_name.lower())
                if src is not None:
                    print("  note: {0}: '{1}' found as '{2}' (letter case differs)".format(doc_id, src_name, src.name))
            if src is None or not src.is_file():
                errors.append("{0}: source file not found in {1}: {2}".format(doc_id, folder, src_name))
                continue
            want.append((src, web_name, src_name))
        if not want:
            errors.append("{0}: no included rows with source files".format(doc_id))
            continue
        names = [w[1] for w in want]
        if len(set(names)) != len(names):
            errors.append("{0}: two rows have the same web_name".format(doc_id))
            continue
        plans.append((doc_id, want))
    if "B2-I035" in seen and "item 2 back.jpg" in listing:
        print("WARNING: '{0}' exists in {1}, but B2-I035 has only one row in the scan map. "
              "It was not used; add a back row for B2-I035 if it belongs to this document.".format(
                  listing["item 2 back.jpg"].name, folder))
    if errors:
        print("REFUSED: nothing was changed.")
        for e in errors:
            print("  - " + e)
        return 1

    sys.path.insert(0, str(SCRIPT_DIR))
    import build  # nrg/scripts/build.py
    site = build.site_cfg()
    long_side = int(site.get("long_side_px") or 2400)
    thumb_side = int(site.get("thumb_long_px") or 320)
    jq = int(site.get("jpeg_quality") or 85)

    for doc_id, want in plans:
        print("{0}:".format(doc_id))
        keep = set(w[1] for w in want)
        orig_dir = NRG_DIR / "originals" / doc_id
        orig_dir.mkdir(parents=True, exist_ok=True)
        for src, web_name, src_name in want:
            dest = orig_dir / web_name
            existed = dest.exists()
            shutil.copyfile(str(src), str(dest))
            print("  copied {0} -> nrg/originals/{1}/{2}{3}".format(
                src_name, doc_id, web_name, " (overwrote the old copy)" if existed else ""))
        for p in sorted(orig_dir.iterdir()):
            if p.is_file() and p.name not in keep:
                p.unlink()
                print("  removed nrg/originals/{0}/{1} (no row uses it)".format(doc_id, p.name))
        for sub in ("web", "thumbs"):
            d = Path(viewer) / "images" / sub
            for p in sorted(d.glob(doc_id + "-*")):
                if p.is_file() and p.name[len(doc_id) + 1:] not in keep:
                    p.unlink()
                    print("  removed doc-viewer/images/{0}/{1} (no row uses it)".format(sub, p.name))
        for src, web_name, src_name in sorted(want, key=lambda w: w[1]):
            original = orig_dir / web_name
            fname = "{0}-{1}".format(doc_id, web_name)
            dest_web = Path(viewer) / "images" / "web" / fname
            dest_th = Path(viewer) / "images" / "thumbs" / fname
            with build.Image.open(str(original)) as im:
                build.save_resized(im, dest_web, long_side, jq, "JPEG")
            with build.Image.open(str(original)) as im:
                build.save_resized(im, dest_th, thumb_side, 80, "JPEG")
            print("  made doc-viewer/images/web/{0} and images/thumbs/{0}".format(fname))

    print("Rebuilding {0} page(s):".format(len(plans)))
    rebuild_pages([p[0] for p in plans], Path(scan_map), Path(catalog), Path(viewer), Path(site_config), False)
    print("Done. Review with: git status")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Tidy scan-map.csv after OpenOffice, and rebuild single viewer pages.")
    ap.add_argument("--fix", action="store_true", help="Save the tidied scan-map.csv (default: only report)")
    ap.add_argument("--rebuild-pages", nargs="+", metavar="ID", default=[],
                    help="Catalog IDs whose viewer pages should be rebuilt, e.g. B1-S04-I04")
    ap.add_argument("--suggest-order", nargs="+", metavar="ID", default=[],
                    help="Read-only: show the page_order/side sort_scans.py gives each source file of these IDs")
    ap.add_argument("--from-originals", action="store_true",
                    help="Allow making web copies from nrg/originals/<ID>/ for pages that have no scans online yet")
    ap.add_argument("--replace-from-source", nargs="+", metavar="ARG", default=[],
                    help="FOLDER ID [ID ...]: replace the scans of these IDs with the source files named in their scan-map rows")
    ap.add_argument("--scan-map", default=str(DEFAULT_SCAN_MAP))
    ap.add_argument("--catalog", default=str(DEFAULT_CATALOG))
    ap.add_argument("--viewer", default=str(DEFAULT_VIEWER))
    ap.add_argument("--site-config", default=str(DEFAULT_SITE_CONFIG))
    args = ap.parse_args()

    tidy_scan_map(Path(args.scan_map), args.fix)
    if args.suggest_order:
        print("Suggested order (sort_scans.py rules):")
        suggest_order(args.suggest_order, load_scan_map(Path(args.scan_map)))
    if args.replace_from_source:
        if len(args.replace_from_source) < 2:
            sys.exit("--replace-from-source needs a folder and at least one catalog ID")
        code = replace_from_source(args.replace_from_source[0], args.replace_from_source[1:],
                                   Path(args.scan_map), Path(args.catalog),
                                   Path(args.viewer), Path(args.site_config))
        sys.exit(code)
    if args.rebuild_pages:
        print("Rebuilding {0} page(s) in {1}:".format(len(args.rebuild_pages), args.viewer))
        rebuild_pages(args.rebuild_pages, Path(args.scan_map), Path(args.catalog),
                      Path(args.viewer), Path(args.site_config), args.from_originals)


if __name__ == "__main__":
    main()
