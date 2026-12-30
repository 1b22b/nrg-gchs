#!/usr/bin/env python3
"""Build the New River Genealogy historic-documents site.

One command does everything: migrate/update the engine catalog, resize
originals into web copies and thumbnails (incremental), and generate
static HTML plus a JSON search index.

Usage (from the doc-engine folder):
    python3 scripts/build.py           # sample set in settings/site.json
    python3 scripts/build.py --all     # a page for every catalog row
    python3 scripts/build.py --remigrate

Originals stay in originals/ and are never copied into dist/.
Never hand-edit files under dist/.
"""

# Display labels for the status field (internal values stay draft/unverified/verified).
STATUS_LABELS = {
    "draft": "Not Transcribed",
    "unverified": "Transcribed, unverified",
    "verified": "Transcribed",
}
import argparse
import csv
import json
import re
import shutil
import sys
from html import escape
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from person_sort import extract_sort_override, unique_people_options

try:
    from PIL import Image, ImageOps
except ImportError:
    sys.exit(
        "Pillow is required. On Linux: python3 -m pip install --user Pillow\n"
        "or: sudo apt install python3-pil"
    )

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / "settings"
CATALOG_DIR = ROOT / "catalog"
GLOSSARY_PATH = ROOT / "glossary" / "glossary.json"
TERMS_PATH = ROOT / "glossary" / "terms.json"
ORIGINALS = ROOT / "originals"
STATIC = ROOT / "static"
TEMPLATES = ROOT / "templates"
DIST = ROOT / "dist"
GCHS_CATALOG = Path("/workspace/gchs-catalog/catalog.csv")

ENGINE_COLS = [
    "id", "title", "current_location", "counties", "people", "enslaved_people",
    "places", "document_type", "subject", "date", "date_sortable", "date_certainty",
    "era", "era_override", "source", "rights", "credit_line", "status",
    "anomalies", "notes", "images", "transcription_file",
]


def load_json(path      ):
    return json.loads(path.read_text())


SITE_JSON = SETTINGS / "site.json"


def site_cfg():
    return load_json(SITE_JSON)


# ---------- per-edition shell (site stylesheet, header, footer, family links) ----------
def is_standalone(site):
    """True when the edition ships no site stylesheet (e.g. a stand-alone GCHS build)."""
    return not (site.get("site_stylesheets") or [])


def _site_href(path, root):
    """Config paths are written relative to the viewer's top folder; prefix root for document pages."""
    if not path:
        return ""
    if re.match(r"^([a-z][a-z0-9+.-]*:)?//", path, flags=re.I) or path.startswith("/"):
        return escape(path)
    return escape(root + path)


def shell_mapping(site, root, right_text=""):
    """Template values for the head links, header, footer, and breadcrumb home link."""
    standalone = is_standalone(site)
    if standalone:
        links = [root + "css/standalone.css"]
        scripts = [root + "js/darkmode.js"]
    else:
        links = [_site_href(h, root) for h in site.get("site_stylesheets") or []]
        scripts = [_site_href(h, root) for h in site.get("site_scripts") or []]
    head_links = "\n".join(f'<link rel="stylesheet" href="{h}">' for h in links)
    bg = site.get("standalone_background") or ""
    if standalone and bg:
        # Edition colour instead of the stand-alone photo background (e.g. GCHS parchment).
        head_links += (f'\n<style>body {{ background: {escape(bg)}; }} '
                       f'html.dark body {{ background: #111; }}</style>')
    head_scripts = "\n".join(f'<script src="{h}"></script>' for h in scripts)

    credit = escape(site.get("collection_credit") or "")
    tagline = escape(site.get("site_tagline") or "")
    banner_src = site.get("site_banner_image") or ""
    home = _site_href(site.get("site_home_href") or "", root)
    if banner_src:
        img = (
            f'<img src="{_site_href(banner_src, root)}" width="75%" '
            f'alt="{escape(site.get("site_banner_alt") or site["site_name"])}">'
        )
        if home:
            img = f'<a href="{home}">{img}</a>'
        banner = f'<div class="site-banner">{img}</div>\n<hr>\n'
    else:
        banner = ""
    if banner_src:
        org, sub = credit, ""
    else:
        org, sub = escape(site["site_name"]), tagline

    foot_img = site.get("site_footer_image") or ""
    if foot_img and home:
        footer = (
            f'<a href="{home}"><div class="divider-container">'
            f'<hr class="divider-line">'
            f'<img src="{_site_href(foot_img, root)}" alt="{escape(site.get("site_home_label") or "Home")}" class="footer-img">'
            f'</div></a>\n'
        )
    else:
        footer = ""
    footer += f'<footer class="page-foot">{escape(site["site_name"])} · {credit}</footer>'

    crumb_home = ""
    if home:
        label = escape(site.get("site_home_label") or "Home")
        crumb_home = f'<li><a href="{home}">{label}</a></li>'
    return {
        "site_head_links": head_links,
        "site_head_scripts": head_scripts,
        "site_favicon": _site_href(site.get("site_favicon") or "images/favicon.ico", root),
        "site_banner": banner,
        "site_footer": footer,
        "masthead_org": org,
        "masthead_sub": sub,
        "masthead_right": right_text,
        "sheet_class": " has-banner" if banner_src else "",
        "crumb_home": crumb_home,
        "viewer_index_label": escape(site.get("viewer_index_label") or "Historic Documents"),
    }


def apply_person_links(html, site, root):
    """Apply the edition's family-page setting to person links in a transcription.

    link_family_pages true:  links to family_pages_base become relative links from docs/ pages
                             (root + '../' + path), so the viewer stays portable inside the site.
    link_family_pages false: names render as plain text (no href, no placeholder toast; data-p is kept
                             for the Front/Back highlights). Use this for the GCHS edition.
    """
    if not html:
        return html
    base = site.get("family_pages_base") or ""
    link_family = site.get("link_family_pages", True)

    def repl(m):
        attrs, inner = m.group(1), m.group(2)
        href_m = re.search(r'\bhref="([^"]*)"', attrs)
        href = href_m.group(1) if href_m else ""
        if not link_family:
            # Plain text: no href, no "page not built yet" toast, but keep data-p for Front/Back highlights.
            attrs = re.sub(r'\s*\bhref="[^"]*"', "", attrs)
            attrs = re.sub(r'\s*\bdata-placeholder="[^"]*"', "", attrs)
            return "<a" + attrs + ' data-plain="1">' + inner + "</a>"
        if base and href.startswith(base):
            new_href = root + "../" + href[len(base):]
            return "<a" + attrs.replace('href="' + href + '"', 'href="' + new_href + '"') + ">" + inner + "</a>"
        return m.group(0)

    html = re.sub(r'<a\b([^>]*\bdata-p="[^"]+"[^>]*)>(.*?)</a>', repl, html, flags=re.I | re.S)
    if not link_family:
        # The legend's "linked name" sample has no meaning when names are not links.
        html = re.sub(r'\s*<li><a class="person" href="#"[^>]*>[^<]*</a></li>', "", html)
    return html


def eras_cfg():
    return load_json(SETTINGS / "eras.json")["eras"]


def types_cfg():
    return load_json(SETTINGS / "document-types.json")["types"]


def glossary():
    return load_json(GLOSSARY_PATH)["entries"]


def era_for(date_sortable     , override      = "", eras=None):
    if override:
        return override
    eras = eras or eras_cfg()
    m = re.match(r"^(\d{4})", date_sortable or "")
    if not m:
        return ""
    year = int(m.group(1))
    for e in eras:
        start = e["start"] if e["start"] is not None else -10**9
        end = e["end"] if e["end"] is not None else 10**9
        if start <= year <= end:
            return e["id"]
    return ""


def era_meta(era_id     , eras=None):
    for e in eras or eras_cfg():
        if e["id"] == era_id:
            return e
    return None


def split_list(val     ):
    if not val:
        return []
    return [x.strip() for x in re.split(r";|\|", val) if x.strip()]


def person_parts(entry     ):
    """'Name (role)' -> (name, role)."""
    m = re.match(r"^(.*?)\s*\((.+)\)\s*$", entry)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return entry.strip(), ""


# ---------- catalog migrate ----------
def derive_title(row      )       :
    names = split_list(row.get("names") or "")
    typ = (row.get("doc_type") or "").strip()
    date = (row.get("date_as_shown") or "").strip()
    if " v." in " ".join(names).lower() or len(names) >= 2 and typ.lower().startswith("court"):
        if len(names) >= 2:
            head = f"{names[0]} v. {names[1]}"
        else:
            head = names[0] if names else typ or row["doc_id"]
    elif names:
        head = names[0]
        if typ:
            head = f"{typ}: {head}"
    else:
        head = typ or row["doc_id"]
    if date:
        head = f"{head}, {date}"
    return head


TYPE_ALIASES = {
    "promissary note": "Promissory note",
    "court order": "Court order",
}


def migrate_row(old      , site      )        :
    typ = (old.get("doc_type") or "").strip()
    typ = TYPE_ALIASES.get(typ.lower(), typ)
    types = set(types_cfg())
    if typ and typ not in types:
        # keep the original wording; the controlled list can be extended later
        pass
    date = old.get("date_as_shown") or ""
    sortable = old.get("date_sortable") or ""
    override = ""
    era = era_for(sortable, override)
    status = "draft"
    notes = old.get("notes") or ""
    return {
        "id": old["doc_id"],
        "title": derive_title(old),
        "current_location": old.get("current_location") or "",
        "counties": site.get("default_county") or "Giles",
        "people": old.get("names") or "",
        "enslaved_people": "",
        "places": "",
        "document_type": typ,
        "subject": "",
        "date": date,
        "date_sortable": sortable,
        "date_certainty": old.get("date_certainty") or "",
        "era": era,
        "era_override": override,
        "source": site.get("source_default") or "",
        "rights": site.get("rights_default") or "",
        "credit_line": site.get("credit_line_default") or "",
        "status": status,
        "anomalies": old.get("anomalies") or "",
        "notes": notes,
        "images": "",
        "transcription_file": "",
    }


def images_from_originals(doc_id     )        :
    folder = ORIGINALS / doc_id
    if not folder.is_dir():
        return []
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"})
    out = []
    for i, p in enumerate(files, 1):
        name = p.stem.lower()
        if "front" in name:
            role = "front"
        elif "back" in name:
            role = "back"
        elif "inside" in name:
            role = "inside"
        elif "envelope" in name:
            role = "envelope"
        else:
            role = "page"
        label = role.replace("-", " ").title() if role != "page" else f"Page {i}"
        if role == "front":
            label = "Front"
        elif role == "back":
            label = "Back"
        out.append({
            "role": role,
            "original": str(p.relative_to(ROOT)),
            "alt": f"{doc_id} {label}",
            "label": label,
        })
    return out


def write_catalog(rows            , path      ):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ENGINE_COLS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            row = dict(r)
            if isinstance(row.get("images"), list):
                row["images"] = json.dumps(row["images"], ensure_ascii=False)
            w.writerow({k: row.get(k, "") for k in ENGINE_COLS})


def read_catalog(path      )              :
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    for r in rows:
        imgs = r.get("images") or ""
        if imgs.startswith("["):
            try:
                r["images"] = json.loads(imgs)
            except json.JSONDecodeError:
                r["images"] = []
        else:
            r["images"] = []
    return rows


SAMPLE_ENRICHMENT = {
    "B1-S01-I01": {
        "title": "Philip Lybrook v. David Millirons",
        "document_type": "Capias",
        "people": "Philip Lybrook (plaintiff); David Millirons (defendant); David French (clerk); J. McDonald (deputy sheriff); E. McDonald (sheriff, inferred); J. Chapman (role uncertain)",
        "places": "Giles County Courthouse, Pearisburg; Giles County, Virginia",
        "subject": "Capias in an action of debt; $26.21 and damages",
        "counties": "Giles",
        "status": "verified",
        "transcription_file": "transcriptions/B1-S01-I01.html",
        "notes": "Capias (writ of arrest) issued by the Giles County Court on 29 October 1811. The inventory listed this as a court order; the printed form is a capias. Names on the writ: Philip Lybrook, David Millirons (inventory spelling Mellirong), clerk David French.",
    },
    "B1-S01-I03": {
        "title": "Summons for John Peck",
        "document_type": "Court summons",
        "people": "John Peck; Edward McDonald (sheriff); John Cook",
        "places": "Giles County Courthouse, Pearisburg; Giles County, Virginia",
        "counties": "Giles",
        "subject": "Summons",
    },
    "B1-S09-I01": {
        "title": "Receipt: Holten Munsey paying Jacob Stinson",
        "document_type": "Receipt",
        "people": "Holten Munsey; Jacob Stinson; Zachriah Munsey",
        "places": "Giles County, Virginia",
        "counties": "Giles",
    },
    "B1-S12-I02": {
        "title": "Testimony of Jacob Stinson, Zachariah Munsey, and Holton Munsey",
        "document_type": "Testimony",
        "people": "Jacob Stinson; Zachariah Munsey; Holton Munsey",
        "places": "Giles County, Virginia",
        "counties": "Giles",
    },
    "B3B-I166": {
        "title": "Justices of the peace for Giles County, 1 May 1806",
        "document_type": "Justice of the peace appointment",
        "people": "George Pearis; Thomas Shannon; Christian Snidow; David French; David Johnston; Isaac Chapman; John Kirk; John Peck; Christopher Champ; John Burk; James Bean",
        "places": "Giles County, Virginia; Giles County Courthouse, Pearisburg",
        "counties": "Giles",
        "subject": "Commission of justices of the peace",
    },
    "B3B-I051": {
        "title": "William Oney obligation to Pack and Caperton",
        "document_type": "Debt obligation",
        "people": "William Oney; Pack; Hugh Caperton",
        "places": "Giles County, Virginia",
        "counties": "Giles",
        "subject": "Debt",
    },
    "B3A-I001": {
        "title": "Appointment of Samuel Bish, surveyor of roads",
        "document_type": "Road surveyor appointment",
        "people": "Samuel Bish; Francis Farley",
        "places": "Giles County, Virginia; Big Sugar Run",
        "counties": "Giles",
    },
    "B2-I181": {
        "title": "Jacob Pauley and Amos Bruce, court appearance",
        "document_type": "Court appearance",
        "people": "Jacob Pauley; Amos Bruce",
        "places": "Giles County Courthouse, Pearisburg; Giles County, Virginia",
        "counties": "Giles",
    },
    "CW1-012": {
        "title": "Dorman to his brother Boli, 9 December 1862",
        "document_type": "Letter (family)",
        "people": "W. B. Dorman; Boli; Capt. Straley",
        "places": "Camp of Instruction; Floyd County, Virginia; Giles County, Virginia",
        "counties": "Giles; Floyd",
        "subject": "Deserters in Floyd; men from Straley's company",
    },
    "CW2-006": {
        "title": "Letter from Willoughby at Camp Narrows",
        "document_type": "Letter (Confederate soldier)",
        "people": "Willoughby",
        "places": "Camp Narrows (Narrows of New River); Giles County, Virginia",
        "counties": "Giles",
    },
    "CW2-012": {
        "title": "Echols circular on certificates of disability",
        "document_type": "Order (circular, Echols)",
        "people": "Gen. Echols",
        "places": "Camp Narrows (Narrows of New River); Giles County, Virginia",
        "counties": "Giles",
        "subject": "Certificates of disability",
    },
    "CW1-016": {
        "title": "Military commissioner to the sheriff of Giles County, Simon Brooks",
        "document_type": "Letter (military commissioner)",
        "people": "Simon Brooks; Edie Coleman (Brooks); C. C. Stauffer; Sheriff of Giles County",
        "places": "Staffordsville, Virginia; Giles County, Virginia; Christiansburg, Virginia",
        "counties": "Giles; Montgomery; Pulaski",
        "subject": "A colored man, Simon Brooks, seeking his mother Edie Coleman (formerly Edie Brooks) near Staffordsville, 1867",
        "notes": "Reconstruction-era letter (23 September 1867). Simon Brooks is described as a colored man looking for his mother; he is not tagged under enslaved_people because the letter is dated after emancipation and does not name him as enslaved.",
    },
    "B3C-I005": {
        "title": "E.G. Booth letter on the estate of William Eggleston",
        "document_type": "Letter",
        "people": "E.G. Booth; William Eggleston; Geo. W. Cox",
        "places": "Philadelphia, Pennsylvania; Pearisburg, Virginia; Giles County, Virginia",
        "counties": "Giles",
        "subject": "Final settlement of an estate",
    },
    "B3C-I004": {
        "title": "Appraisement of the estate of J. Peck",
        "document_type": "Estate appraisement",
        "people": "J. Peck; Hugh T. Peck",
        "places": "Giles County, Virginia",
        "counties": "Giles",
        "subject": "Estate appraisement",
    },
    "B3B-I005": {
        "title": "William Oris, constable, Walker's Creek District",
        "document_type": "Constable fee bond",
        "people": "William Oris; James Davis",
        "places": "Walker's Creek District; Giles County, Virginia",
        "counties": "Giles",
        "anomalies": "missing_scan; no scan between Sleeve 46 (sticker 4) and Sleeve 47 (sticker 6).",
    },
}


def ensure_catalog(remigrate      , site      )              :
    dest = CATALOG_DIR / "catalog.csv"
    existing = {r["id"]: r for r in read_catalog(dest)} if dest.exists() and not remigrate else {}
    if not GCHS_CATALOG.exists() and not existing:
        sys.exit(f"No engine catalog at {dest} and no source catalog at {GCHS_CATALOG}")
    source_rows = list(csv.DictReader(GCHS_CATALOG.open(encoding="utf-8"))) if GCHS_CATALOG.exists() else []
    out = []
    seen = set()
    if source_rows:
        for old in source_rows:
            mid = old["doc_id"]
            seen.add(mid)
            row = migrate_row(old, site)
            if mid in existing:
                # Keep hand-edits to the engine catalog; only fill empty fields from a fresh migrate.
                keep = existing[mid]
                for k in ENGINE_COLS:
                    if k == "images":
                        continue
                    if (keep.get(k) or "").strip():
                        row[k] = keep[k]
                if keep.get("images"):
                    row["images"] = keep["images"]
            if mid in SAMPLE_ENRICHMENT:
                row.update({k: v for k, v in SAMPLE_ENRICHMENT[mid].items() if k != "images"})
            if mid in site.get("verified_ids", []):
                row["status"] = "verified"
            imgs = images_from_originals(mid)
            if imgs:
                row["images"] = imgs
            elif not row.get("images"):
                row["images"] = []
            row["era"] = era_for(row.get("date_sortable") or "", row.get("era_override") or "")
            out.append(row)
    else:
        # No source catalog on this machine (normal outside the box): use the engine
        # catalog as is, but always pick up whatever scans are in originals/<id>/.
        out = list(existing.values())
        for row in out:
            imgs = images_from_originals(row["id"])
            if imgs:
                row["images"] = imgs
            elif not row.get("images"):
                row["images"] = []
    write_catalog(out, dest)
    print(f"Catalog: {len(out)} rows at {dest}")
    return out



# ---------- Pillow compatibility (older Pillow, e.g. 5.x on Linux Mint 19) ----------
try:
    _LANCZOS = Image.Resampling.LANCZOS
except AttributeError:
    _LANCZOS = Image.LANCZOS


def _exif_transpose(im):
    """ImageOps.exif_transpose with a fallback for Pillow < 6."""
    if hasattr(ImageOps, "exif_transpose"):
        return ImageOps.exif_transpose(im)
    try:
        exif = im._getexif() or {}
    except Exception:
        exif = {}
    ops = {2: (Image.FLIP_LEFT_RIGHT,), 3: (Image.ROTATE_180,), 4: (Image.FLIP_TOP_BOTTOM,),
           5: (Image.FLIP_LEFT_RIGHT, Image.ROTATE_90), 6: (Image.ROTATE_270,),
           7: (Image.FLIP_LEFT_RIGHT, Image.ROTATE_270), 8: (Image.ROTATE_90,)}
    out = im
    for op in ops.get(exif.get(0x0112, 1), ()):
        out = out.transpose(op)
    return out if out is not im else im.copy()

# ---------- images ----------
def needs_rebuild(src      , dest      )        :
    if not dest.exists():
        return True
    return dest.stat().st_mtime < src.stat().st_mtime


def save_resized(im             , dest      , long_side     , quality     , fmt     ):
    dest.parent.mkdir(parents=True, exist_ok=True)
    work = _exif_transpose(im).convert("RGB") if im.mode in {"RGBA", "P", "LA"} and fmt != "WEBP" else _exif_transpose(im)
    if fmt == "JPEG" and work.mode != "RGB":
        work = work.convert("RGB")
    w, h = work.size
    long = max(w, h)
    if long > long_side:
        scale = long_side / long
        work = work.resize((max(1, int(w * scale)), max(1, int(h * scale))), _LANCZOS)
    if fmt == "JPEG":
        work.save(dest, "JPEG", quality=quality, optimize=True, progressive=True)
    elif fmt == "WEBP":
        work.save(dest, "WEBP", quality=quality, method=6)
    else:
        work.save(dest)


def resize_all(rows            , site      )        :
    """Create web and thumb copies in dist/. Return map doc_id -> list of web image dicts."""
    long_side = int(site.get("long_side_px") or 2400)
    thumb_side = int(site.get("thumb_long_px") or 320)
    jq = int(site.get("jpeg_quality") or 85)
    built = {}
    skipped = 0
    made = 0
    for row in rows:
        imgs = row.get("images") or []
        web_list = []
        for i, info in enumerate(imgs, 1):
            src = ROOT / info["original"] if not Path(info["original"]).is_absolute() else Path(info["original"])
            if not src.exists():
                print(f"  missing original: {src}")
                continue
            stem = f"{row['id']}-{i:02d}-{info.get('role') or 'page'}"
            # Keep JPEG for scans (wide support). WebP is available if a source is already WebP/PNG with alpha.
            ext = ".jpg"
            dest_web = DIST / "images" / "web" / (stem + ext)
            dest_th = DIST / "images" / "thumbs" / (stem + ext)
            if needs_rebuild(src, dest_web):
                with Image.open(src) as im:
                    save_resized(im, dest_web, long_side, jq, "JPEG")
                made += 1
            else:
                skipped += 1
            if needs_rebuild(src, dest_th) or needs_rebuild(dest_web, dest_th):
                with Image.open(src) as im:
                    save_resized(im, dest_th, thumb_side, 80, "JPEG")
            rel_web = f"images/web/{stem}{ext}"
            rel_th = f"images/thumbs/{stem}{ext}"
            try:
                with Image.open(dest_th) as th:
                    th_w, th_h = th.size
            except Exception:
                th_w, th_h = 0, 0
            web_list.append({
                "role": info.get("role") or "page",
                "src": rel_web,
                "thumb": rel_th,
                "thumb_w": th_w,
                "thumb_h": th_h,
                "alt": info.get("alt") or "",
                "label": info.get("label") or f"Page {i}",
            })
        built[row["id"]] = web_list
    print(f"Images: wrote {made} web copies, skipped {skipped} up to date")
    return built


def copy_favicon(site):
    """Copy the edition's own favicon; the GCHS and NRG editions keep separate icons."""
    img_dest = DIST / "images"
    img_dest.mkdir(parents=True, exist_ok=True)
    if site.get("theme") == "gchs":
        favicon = ROOT.parent / "gchs" / "static" / "images" / "favicon.ico"
    else:
        favicon = STATIC / "images" / "favicon.ico"
    dest = img_dest / "favicon.ico"
    if dest.exists() and dest.read_bytes() == favicon.read_bytes():
        return
    shutil.copy2(favicon, dest)


def copy_static(site):
    css_dest = DIST / "css"
    js_dest = DIST / "js"
    font_dest = DIST / "fonts"
    img_dest = DIST / "images"
    for d in (css_dest, js_dest, font_dest, img_dest):
        d.mkdir(parents=True, exist_ok=True)
    shutil.copy2(STATIC / "css" / "viewer.css", css_dest / "viewer.css")
    shutil.copy2(STATIC / "css" / "index.css", css_dest / "index.css")
    shutil.copy2(STATIC / "js" / "viewer.js", js_dest / "viewer.js")
    shutil.copy2(STATIC / "js" / "search.js", js_dest / "search.js")
    for f in (STATIC / "fonts").iterdir():
        if f.name == "Garamond1R.woff" and not is_standalone(site):
            continue  # the site's own stylesheet supplies the body font
        shutil.copy2(f, font_dest / f.name)
    copy_favicon(site)
    if not is_standalone(site):
        # Drop files an earlier stand-alone build may have left in dist/.
        for stale in (css_dest / "darkmode.css", css_dest / "standalone.css", js_dest / "darkmode.js", img_dest / "autumn.jpg", font_dest / "Garamond1R.woff"):
            if stale.exists():
                stale.unlink()
    if is_standalone(site):
        # No site stylesheet to link: ship the stand-alone base styles, background, and dark-mode toggle.
        shutil.copy2(STATIC / "css" / "standalone.css", css_dest / "standalone.css")
        shutil.copy2(STATIC / "js" / "darkmode.js", js_dest / "darkmode.js")
        if not site.get("standalone_background"):
            shutil.copy2(STATIC / "images" / "autumn.jpg", img_dest / "autumn.jpg")
        elif (img_dest / "autumn.jpg").exists():
            (img_dest / "autumn.jpg").unlink()
    era_dest = img_dest / "eras"
    era_dest.mkdir(exist_ok=True)
    for f in (STATIC / "images" / "eras").iterdir():
        shutil.copy2(f, era_dest / f.name)
    # glossary thumbs (transparent SVG/PNG) into dist, not darkened later
    gdest = DIST / "images" / "glossary"
    gdest.mkdir(exist_ok=True)
    thumbs = ROOT / "glossary" / "thumbs"
    if thumbs.exists():
        for f in thumbs.iterdir():
            if f.suffix.lower() in {".svg", ".png", ".webp"}:
                shutil.copy2(f, gdest / f.name)


# ---------- HTML ----------
def subst(template     , mapping      )       :
    def repl(m):
        return str(mapping.get(m.group(1), ""))
    return re.sub(r"\{\{(\w+)\}\}", repl, template)


def glossary_matches(row      , entries      )        :
    hay = " ; ".join([
        row.get("places") or "",
        row.get("people") or "",
        row.get("title") or "",
        row.get("notes") or "",
    ]).lower()
    hits = []
    for e in entries:
        labels = [e["label"]] + (e.get("aliases") or [])
        if any(lbl and lbl.lower() in hay for lbl in labels):
            # date-ranged note
            year = None
            m = re.match(r"^(\d{4})", row.get("date_sortable") or "")
            if m:
                year = int(m.group(1))
            notes = []
            for n in e.get("notes") or []:
                start = int(n["from"]) if n.get("from") else None
                end = int(n["to"]) if n.get("to") else None
                if year is None or (
                    (start is None or year >= start) and (end is None or year <= end)
                ):
                    notes.append(n)
            hits.append((e, notes))
    return hits



def load_terms()        :
    data = load_json(TERMS_PATH)
    return data.get("terms") or data


def used_term_keys(*html_parts     )        :
    keys = []
    seen = set()
    for html in html_parts:
        for k in re.findall(r'data-g="([^"]+)"', html or ""):
            if k not in seen:
                seen.add(k)
                keys.append(k)
    return keys


def terms_for_page(html     , extra_keys=None)        :
    terms = load_terms()
    keys = used_term_keys(html)
    for k in extra_keys or []:
        if k not in keys:
            keys.append(k)
    out = {}
    for k in keys:
        if k in terms:
            entry = {kk: vv for kk, vv in terms[k].items() if not str(kk).startswith("_")}
            out[k] = entry
    return out


def term_notes_panel(used      )       :
    if not used:
        return ""
    items = []
    for key, rec in used.items():
        title = escape(rec.get("title") or key)
        definition = escape(rec.get("definition") or "")
        items.append(f'<dt id="g-{escape(key)}">{title}</dt><dd>{definition}</dd>')
    return (
        "<section class='box' aria-labelledby='mn-h'>"
        "<h2 id='mn-h'>Margin notes</h2>"
        "<p><small>Each marked term in the transcription opens one of these notes.</small></p>"
        "<details><summary>Show all notes</summary>"
        "<dl id='glossary'>" + "".join(items) + "</dl>"
        "</details></section>"
    )


def term_key_for_type(doc_type     )       :
    if not doc_type:
        return ""
    terms = load_terms()
    slug = re.sub(r"[^a-z0-9]+", "", doc_type.lower())
    if slug in terms:
        return slug
    for key, rec in terms.items():
        if (rec.get("title") or "").lower() == doc_type.lower():
            return key
    return ""


def person_mentions(html     )        :
    """slug -> {href, placeholder, label, sides} from a transcription."""
    if not html:
        return {}
    back_at = html.find('id="tp-back"')
    found = {}
    for m in re.finditer(
        r'<a\b([^>]*\bdata-p="([^"]+)"[^>]*)>(.*?)</a>',
        html,
        flags=re.I | re.S,
    ):
        attrs, slug, inner = m.group(1), m.group(2), m.group(3)
        # skip the legend example
        href_m = re.search(r'\bhref="([^"]*)"', attrs)
        href = href_m.group(1) if href_m else ""
        plain = 'data-plain="1"' in attrs
        if href in ("#", "") and not plain:
            continue
        ph_m = re.search(r'\bdata-placeholder="([^"]*)"', attrs)
        label = re.sub(r"<[^>]+>", "", inner)
        label = re.sub(r"\s+", " ", label).strip()
        side = "back" if back_at != -1 and m.start() > back_at else "front"
        rec = found.setdefault(slug, {"href": href, "placeholder": "", "label": label, "sides": set()})
        if href:
            rec["href"] = href
        if ph_m:
            rec["placeholder"] = ph_m.group(1)
        if label:
            rec["label"] = label
        rec["sides"].add(side)
    return found


def slugify_person(name     )       :
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def match_mention(name     , mentions      ):
    if not mentions:
        return None, None
    s = slugify_person(name)
    if s in mentions:
        return s, mentions[s]
    n = name.lower()
    exact = [
        (slug, rec) for slug, rec in mentions.items()
        if (rec.get("label") or "").lower() == n
    ]
    if exact:
        return exact[0]
    last = n.split()[-1] if n.split() else ""
    if last:
        cands = []
        for slug, rec in mentions.items():
            label = (rec.get("label") or "").lower()
            if last == slug or label.endswith(" " + last) or slug.endswith(last):
                cands.append((slug, rec))
        if len(cands) == 1:
            return cands[0]
    return None, None



def load_people_sort_overrides()        :
    path = CATALOG_DIR / "people-sort.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "names" in data:
        data = data["names"]
    return {str(k): str(v) for k, v in (data or {}).items()}


def people_names(people     , overrides_accum              = None)             :
    """Names only, with {sort_name:...} tags stripped (and collected)."""
    names = []
    for item in split_list(people or ""):
        rest, ov = extract_sort_override(item)
        name, role = person_parts(rest)
        if ov and overrides_accum is not None:
            overrides_accum[name] = ov
        if name:
            names.append(name)
    return names

def people_html(people     )       :
    parts = []
    for item in split_list(people):
        rest, _ov = extract_sort_override(item)
        name, role = person_parts(rest)
        if role:
            parts.append(f"{escape(name)} <span class='muted'>({escape(role)})</span>")
        else:
            parts.append(escape(name))
    return "; ".join(parts) or "—"


def render_glossary_panel(row, entries)       :
    hits = glossary_matches(row, entries)
    if not hits:
        return "<p>No glossary notes are linked to this document yet.</p>"
    chunks = []
    for e, notes in hits:
        thumb = ""
        if e.get("thumbnail"):
            # thumbs copied to images/glossary/<filename>
            fn = Path(e["thumbnail"]).name
            thumb = (
                f'<img class="glossary-thumb no-invert" src="../images/glossary/{escape(fn)}" '
                f'alt="" width="140" loading="lazy" decoding="async">'
            )
        credit = f"<div class='g-credit'>{escape(e.get('credit') or '')}</div>" if e.get("credit") else ""
        link = f' <a href="{escape(e["link"])}">Source link</a>' if e.get("link") else ""
        body = [f"<div class='g-body'><p><b>{escape(e['label'])}</b>{link}</p>"]
        for n in notes:
            rng = ""
            if n.get("from") or n.get("to"):
                rng = f" ({n.get('from') or '…'}–{n.get('to') or 'present'})"
            body.append(f"<p>{escape(n['text'])}{escape(rng)}</p>")
            if n.get("sources"):
                body.append("<ul class='glossary-sources'>" + "".join(
                    f"<li>{escape(s)}</li>" for s in n["sources"]
                ) + "</ul>")
        body.append(credit + "</div>")
        chunks.append("<div class='glossary-entry'>" + thumb + "".join(body) + "</div>")
    return "\n".join(chunks)


def viewer_markup(row, web_images, root)       :
    if not web_images:
        return (
            '<div class="placeholder-scan" id="viewer">'
            "The scan of this document is not online yet. "
            "The catalog details below are available now."
            "</div>"
        )
    # Build faces: first image on front, second on back; further pages swap in via JS
    first = web_images[0]
    second = web_images[1] if len(web_images) > 1 else None
    dots = []
    for i, im in enumerate(web_images):
        dots.append(
            f'<button type="button" class="dot" data-i="{i}"'
            f' aria-current="{"true" if i == 0 else "false"}"><i></i>{escape(im["label"])}</button>'
        )
    back_img = ""
    if second:
        back_img = (
            f'<figure class="face face-back" id="faceBack">'
            f'<img id="imgBack" class="scan no-invert" src="{root}{second["src"]}" alt="{escape(second["alt"])}">'
            f"</figure>"
        )
    else:
        back_img = '<figure class="face face-back" id="faceBack" hidden><img id="imgBack" class="scan no-invert" alt=""></figure>'
    tools_flip = "" if len(web_images) < 2 else '<button type="button" class="btn" id="flipBtn">Turn over</button>'
    return f'''
  <section id="viewer">
  <div class="stage" id="stage" tabindex="0">
    <div class="card" id="card" data-side="front">
      <figure class="face face-front" id="faceFront">
        <img id="imgFront" class="scan no-invert" src="{root}{first["src"]}" alt="{escape(first["alt"])}">
      </figure>
      {back_img}
    </div>
    <div class="loupe" id="loupe" aria-hidden="true"></div>
  </div>
  <div class="vbar">
    <div class="pager">
      <button type="button" class="btn arrow" id="prevSide" aria-label="Previous page">‹</button>
      {"".join(dots)}
      <button type="button" class="btn arrow" id="nextSide" aria-label="Next page">›</button>
    </div>
    <div class="tools">
      {tools_flip}
      <button type="button" class="btn" id="loupeBtn" aria-pressed="true">Magnifier</button>
      <button type="button" class="btn" id="fullBtn">Full size</button>
    </div>
  </div>
  <p class="vhint"><span id="pageLabel"></span>
    <span class="kbd-hint"> Arrow keys turn the page. Hover for the magnifier.</span>
  </p>
  <div class="sr-only" id="live" aria-live="polite"></div>
  </section>
'''


def transcription_html(row)       :
    tf = row.get("transcription_file") or ""
    if tf:
        p = CATALOG_DIR / tf
        if p.exists():
            return (
                "<h2 class='col-head' style='margin-top:0'>Transcription</h2>\n"
                + p.read_text(encoding="utf-8")
            )
    notes = (row.get("notes") or "").strip()
    if notes:
        # show inventory verbatim if present
        text = notes
        m = re.search(r"Verbatim:\s*(.*?)(?:\s*\|\s*|$)", text)
        body = escape(m.group(1) if m else text)
        return (
            "<h2 class='col-head' style='margin-top:0'>Notes from the inventory</h2>"
            f"<p>{body}</p>"
            "<p class='muted'>A full diplomatic transcription has not been added yet.</p>"
        )
    return (
        "<h2 class='col-head' style='margin-top:0'>Transcription</h2>"
        "<p class='muted'>No transcription has been added for this document yet.</p>"
    )


def render_document(row, web_images, site, entries, prev_id, next_id):
    root = "../"
    era_id = row.get("era") or era_for(row.get("date_sortable") or "", row.get("era_override") or "")
    meta = era_meta(era_id)
    era_banner = ""
    if meta:
        era_banner = (
            f"<div class='era-banner' data-era='{escape(meta['id'])}'>"
            f"<img class='era-art no-invert' src='{root}images/eras/{escape(Path(meta['art']).name)}' alt=''>"
            f"<span class='era-name'>{escape(meta['label'])}</span>"
            + ("<span class='era-art-note'>Placeholder era art</span>" if site.get("era_art_note", True) else "")
            + "</div>"
        )
        # dark tint via a style tag on html.dark could be in CSS per era; inline is enough with variables
    date = row.get("date") or "Date not recorded"
    if row.get("date_sortable") and re.match(r"^\d{4}", row["date_sortable"]):
        date_html = f"<time datetime='{escape(row['date_sortable'])}'>{escape(date)}</time>"
    else:
        date_html = escape(date)

    def nav_btn(doc_id, label, rel):
        if not doc_id:
            return f'<button type="button" class="btn small ghost" disabled>{label}</button>'
        return f'<a class="btn small ghost" rel="{rel}" href="{escape(doc_id)}.html">{label}</a>'

    prev_next = nav_btn(prev_id, "‹ Previous document", "prev") + nav_btn(next_id, "Next document ›", "next")

    front_only = ""
    roles = [im["role"] for im in web_images]
    if web_images and "back" not in roles and len(web_images) == 1:
        front_only = '<p class="front-only-note">Back not scanned.</p>'

    enslaved = split_list(row.get("enslaved_people") or "")
    enslaved_panel = ""
    if enslaved:
        items = "".join(f"<li>{escape(n)}</li>" for n in enslaved)
        enslaved_panel = (
            "<section class='box' aria-labelledby='ens-h'>"
            "<h2 id='ens-h'>Enslaved people named <span class='enslaved-tag'>Named</span></h2>"
            f"<ul>{items}</ul></section>"
        )

    anomalies = row.get("anomalies") or ""
    anomalies_html = f"<p><b>Anomalies.</b> {escape(anomalies)}</p>" if anomalies else ""

    tx_html = apply_person_links(transcription_html(row), site, root)
    mentions = person_mentions(tx_html)
    people_items = []
    for p in split_list(row.get("people") or ""):
        p, _ov = extract_sort_override(p)
        name, role = person_parts(p)
        slug, ment = match_mention(name, mentions)
        if not slug:
            slug = re.sub(r"[^a-z0-9]+", "", name.lower())
        href = (ment or {}).get("href") or ""
        placeholder = (ment or {}).get("placeholder") or ""
        if href:
            ph = f' data-placeholder="{escape(placeholder)}"' if placeholder else ""
            nm = f'<a class="person" href="{escape(href)}" data-p="{escape(slug)}"{ph}>{escape(name)}</a>'
        else:
            nm = escape(name)
        sides = (ment or {}).get("sides") or set()
        where = ""
        if sides:
            btns = "".join(
                f'<button type="button" data-goto="{s}">{s.title()}</button>'
                for s in ("front", "back") if s in sides
            )
            where = f'<span class="where">{btns}</span>'
        role_html = f'<span class="role">{escape(role)}</span>' if role else ""
        people_items.append(
            f'<li data-p="{escape(slug)}"><span class="nm">{nm}</span>{role_html}{where}</li>'
        )
    people_panel = "<ul>" + "".join(people_items) + "</ul>" if people_items else "<p>No names have been recorded yet.</p>"

    type_key = term_key_for_type(row.get("document_type") or "")
    if type_key:
        type_html = (
            f'<button type="button" class="mn" data-g="{escape(type_key)}">'
            f'{escape(row.get("document_type") or "")}</button>'
        )
    else:
        type_html = escape(row.get("document_type") or "—")

    used_terms = terms_for_page(tx_html, [type_key] if type_key else None)

    places_panel = "<ul>" + "".join(
        f"<li>{escape(p)}</li>" for p in split_list(row.get("places") or "")
    ) + "</ul>" if split_list(row.get("places") or "") else "<p>No places have been recorded yet.</p>"

    subtitle_bits = [row.get("document_type") or "", date]
    if meta:
        subtitle_bits.append(meta["label"])

    doc_json = json.dumps({
        "id": row["id"],
        "mode": "front-only" if front_only else ("flip" if "back" in roles and len(web_images) == 2 else "pages"),
        "pages": [
            {"src": root + im["src"], "thumb": root + im["thumb"], "alt": im["alt"], "label": im["label"], "role": im["role"]}
            for im in web_images
        ],
    }, ensure_ascii=False)

    mapping = {
        "title": escape(row.get("title") or row["id"]),
        "description": escape((row.get("subject") or row.get("notes") or row.get("title") or "")[:300]),
        "site_name": escape(site["site_name"]),
        "site_tagline": escape(site["site_tagline"]),
        "collection_credit": escape(site.get("collection_credit") or ""),
        "masthead_left": escape((row.get("counties") or "Giles") + " County records" if "County" not in (row.get("counties") or "") else row.get("counties") or ""),
        "id": escape(row["id"]),
        "root": root,
        "era_banner": era_banner,
        "status": escape(row.get("status") or "draft"),
        "status_label": escape(STATUS_LABELS.get(row.get("status") or "draft", row.get("status") or "draft")),
        "subtitle": escape(" · ".join(x for x in subtitle_bits if x)),
        "type": type_html,
        "date_html": date_html,
        "counties": escape(row.get("counties") or "—"),
        "people_html": people_html(row.get("people") or ""),
        "places_html": escape(row.get("places") or "—") or "—",
        "prev_next": prev_next,
        "viewer_block": "",
        "front_only_note": front_only,
        "transcription": tx_html,
        "people_panel": people_panel,
        "places_panel": places_panel,
        "enslaved_panel": enslaved_panel,
        "glossary_panel": render_glossary_panel(row, entries),
        "source": escape(row.get("source") or ""),
        "rights": escape(row.get("rights") or ""),
        "credit_line": escape(row.get("credit_line") or ""),
        "anomalies_html": anomalies_html,
        "doc_json": doc_json,
        "doc_terms_json": json.dumps(used_terms, ensure_ascii=False),
        "term_notes_panel": term_notes_panel(used_terms),
    }
    # Insert viewer markup into a placeholder region: replace the empty section
    mapping["viewer_block"] = viewer_markup(row, web_images, root)
    mapping.update(shell_mapping(site, root, escape(row["id"])))
    html = subst((TEMPLATES / "document.html").read_text(encoding="utf-8"), mapping)
    # dark tint for era banner
    if meta:
        html = html.replace(
            f"--era-tint:{meta['tint']};--era-accent:{meta['accent']}",
            f"--era-tint:{meta['tint']};--era-accent:{meta['accent']}",
        )
        # add a page-level style for dark tint
        html = html.replace(
            "</head>",
            (
                f"<style>"
                f".era-banner {{ --era-tint: {meta['tint']}; --era-accent: {meta['accent']}; }}"
                f"html.dark .era-banner {{ --era-tint: {meta['dark_tint']}; --era-accent: {meta.get('dark_accent') or meta['accent']}; }}"
                f"</style>\n</head>"
            ),
            1,
        )
    return html


def era_chips_html(site, eras, root=""):
    chips = []
    for e in eras:
        icon = ""
        if site.get("theme") != "gchs":
            art = f"{root}images/eras/{Path(e['art']).name}"
            icon = f"<img class='no-invert' src='{art}' alt=''>"
        chips.append(
            f"<button type='button' class='era-chip' data-era='{escape(e['id'])}' aria-pressed='false'>"
            f"{icon}{escape(e['label'])}</button>"
        )
    return "\n".join(chips)


def render_index(rows, web_map, site, eras):
    mapping = {
        "site_name": escape(site["site_name"]),
        "site_tagline": escape(site["site_tagline"]),
        "collection_credit": escape(site.get("collection_credit") or ""),
        "era_chips": era_chips_html(site, eras, ""),
        "index_intro": escape(site.get("index_intro") or "A sample from the Giles County Historical Society collection. Use the filters to browse by era, county, type, people, places, or status."),
    }
    mapping.update(shell_mapping(site, "", ""))
    mapping["masthead_left"] = "Giles County, Virginia<br>and the New River region"
    if site.get("theme") == "gchs":
        mapping["masthead_left"] = ""
        if site.get("viewer_index_label") == site.get("site_tagline"):
            mapping["masthead_sub"] = ""
    html = subst((TEMPLATES / "index.html").read_text(encoding="utf-8"), mapping)
    html = html.replace('id="doc-list" id="results"', 'id="doc-list"')
    rules = []
    for e in eras:
        rules.append(
            f".era-chip[data-era='{e['id']}'] {{ --chip-tint: {e['tint']}; --chip-accent: {e['accent']}; }}"
        )
        rules.append(
            f"html.dark .era-chip[data-era='{e['id']}'] {{ --chip-tint: {e['dark_tint']}; --chip-accent: {e.get('dark_accent') or e['accent']}; }}"
        )
    html = html.replace("</head>", "<style>" + "".join(rules) + "</style>\n</head>", 1)
    return html


def search_index(rows, web_map, eras):
    file_overrides = load_people_sort_overrides()
    tag_overrides = {}
    docs = []
    all_people = []
    for r in rows:
        images = web_map.get(r["id"]) or []
        people = people_names(r.get("people") or "", tag_overrides)
        all_people.extend(people)
        era_id = r.get("era") or ""
        meta = era_meta(era_id, eras)
        docs.append({
            "id": r["id"],
            "title": r.get("title") or r["id"],
            "href": f"docs/{r['id']}.html",
            "date": r.get("date") or "",
            "date_sortable": r.get("date_sortable") or "",
            "type": r.get("document_type") or "",
            "era": meta["label"] if meta else "",
            "era_id": era_id,
            "status": r.get("status") or "draft",
            "status_label": STATUS_LABELS.get(r.get("status") or "draft", r.get("status") or "draft"),
            "counties": split_list(r.get("counties") or ""),
            "people": people,
            "places": split_list(r.get("places") or ""),
            "has_enslaved": bool(split_list(r.get("enslaved_people") or "")),
            "thumb": (images[0]["thumb"] if images else ""),
            "thumb_w": (images[0].get("thumb_w") or 0) if images else 0,
            "thumb_h": (images[0].get("thumb_h") or 0) if images else 0,
            "notes": (r.get("notes") or "")[:400],
        })
    overrides = {**file_overrides, **tag_overrides}
    return {
        "documents": docs,
        "people": unique_people_options(all_people, overrides),
    }


def pages_to_build(rows, site, all_rows      ):
    if all_rows:
        return rows
    sample = set(site.get("sample_ids") or [])
    chosen = [r for r in rows if r["id"] in sample]
    # keep sample order
    order = {i: n for n, i in enumerate(site.get("sample_ids") or [])}
    chosen.sort(key=lambda r: order.get(r["id"], 999))
    return chosen


def main():
    ap = argparse.ArgumentParser(description="Build the NRG historic-documents site")
    ap.add_argument("--all", action="store_true", help="Generate a page for every catalog row")
    ap.add_argument("--remigrate", action="store_true", help="Rebuild the engine catalog from the GCHS catalog, then re-apply sample enrichment")
    ap.add_argument("--site-config", help="Edition settings file (default: settings/site.json). For example a GCHS edition.")
    ap.add_argument("--dist", help="Output folder (default: dist). Use a different one for each edition.")
    args = ap.parse_args()
    global SITE_JSON, DIST
    if args.site_config:
        SITE_JSON = Path(args.site_config).resolve()
    if args.dist:
        DIST = Path(args.dist).resolve()

    site = site_cfg()
    eras = eras_cfg()
    entries = glossary()
    DIST.mkdir(parents=True, exist_ok=True)

    rows = ensure_catalog(args.remigrate, site)
    chosen = pages_to_build(rows, site, args.all)
    print(f"Building {len(chosen)} document page(s)")

    web_map = resize_all(chosen, site)
    copy_static(site)

    docs_dir = DIST / "docs"
    if docs_dir.exists():
        shutil.rmtree(docs_dir)
    docs_dir.mkdir()

    ids = [r["id"] for r in chosen]
    for i, row in enumerate(chosen):
        prev_id = ids[i - 1] if i else ""
        next_id = ids[i + 1] if i < len(ids) - 1 else ""
        html = render_document(row, web_map.get(row["id"]) or [], site, entries, prev_id, next_id)
        (docs_dir / f"{row['id']}.html").write_text(html, encoding="utf-8")

    (DIST / "index.html").write_text(render_index(chosen, web_map, site, eras), encoding="utf-8")
    (DIST / "search-index.json").write_text(
        json.dumps(search_index(chosen, web_map, eras), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    # wrangler-friendly stub already in the source tree; copy a note into dist
    (DIST / "README.txt").write_text(
        "Generated output. Do not hand-edit. Rebuild with: python3 scripts/build.py\n",
        encoding="utf-8",
    )
    print(f"Wrote {DIST / 'index.html'} and {len(chosen)} pages in {docs_dir}")


if __name__ == "__main__":
    main()
