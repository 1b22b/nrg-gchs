# Historic documents engine (New River Genealogy)

A static site generator for historic document pages. This is the NRG version (Garamond, red links, parchment boxes, the site’s dark-mode toggle). A more stripped-down Giles County Historical Society theme can reuse the same catalog, glossary, and build later.

Do not hand-edit anything under `dist/`. Change the catalog, glossary, settings, originals, or templates, then rebuild.

## What you need

- Python 3 (Linux is fine; no paid tools)
- Pillow, for image resizing

Install Pillow on Linux, in a virtualenv or with pip:

```bash
sudo apt update
sudo apt install python3-pip python3-venv
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Or, without a virtualenv:

```bash
python3 -m pip install --user Pillow
```

Some distributions also package it as `sudo apt install python3-pil`.

## Workflow

1. Add or edit rows in `catalog/catalog.csv` (the engine’s catalog — a Dublin Core-compatible extension of the GCHS catalog, kept alongside it; the original `/workspace/gchs-catalog/catalog.csv` is never overwritten).
2. Put **full-size scans** in `originals/<document-id>/`. Name files so the role is clear, for example `01-front.jpg`, `02-back.jpg`, `03.jpg`. This folder is never deployed.
3. Optionally add place/person glossary entries in `glossary/glossary.json` and thumbnails in `glossary/thumbs/` (transparent PNG, WebP, or SVG; shown at 120–160px, saved at 2× when you provide a raster). Add reusable transcription term notes (capias, bailiwick, and so on) in `glossary/terms.json`. Mark a term in a transcription with `<button type="button" class="mn" data-g="the-key">…</button>`. The build emits only the terms that page uses.
4. Run **one** build command from this folder:

```bash
python3 scripts/build.py
```

That command:

- Updates the engine catalog from the GCHS catalog when needed, without discarding later edits
- Uses Pillow to make a web copy of each original (about 2400px on the long side, JPEG at quality 85) and a thumbnail (320px)
- **Skips** an image when the web copy is already newer than the original, so reruns are incremental
- Writes only the resized copies, HTML, CSS, JS, and fonts into `dist/` (originals stay out)
- Builds the sample set listed in `settings/site.json` (`sample_ids`). To build a page for every catalog row, use `python3 scripts/build.py --all`.

5. Preview locally. The NRG edition links the real site stylesheet with relative paths (`../css.css`), so it only looks right sitting one folder below the site root, at `/doc-viewer/`. This script serves `dist/` there, with the shared site files (css.css, site-width.css, darkmode.js, banner and background images) downloaded once from newrivergenealogy.org into `preview-site/` (git-ignored):

```bash
python3 scripts/preview.py
```

Then open http://127.0.0.1:8000/doc-viewer/ (index) or a document such as http://127.0.0.1:8000/doc-viewer/docs/B1-S01-I01.html. Use `--port 8765` to change the port, or `--site-dir PATH` to use a local copy of the site root instead of downloading. (The old `python3 -m http.server --directory dist` needs Python 3.7 or newer and would not find `../css.css`.)

6. Deploy with Wrangler to Cloudflare Pages (when you are ready; this pass does not deploy):

```bash
npx wrangler pages deploy dist --project-name nrg-documents
```

See `wrangler.toml`. Do not upload `originals/`.

## Catalog fields

The engine catalog lives at `catalog/catalog.csv`. Columns, with a rough Dublin Core mapping:

| Column | Notes |
| --- | --- |
| `id` | Permanent identifier (dc:identifier). Same as the GCHS `doc_id`. |
| `title` | Display title (dc:title). Added because pages need a heading; confirm if you want this official. |
| `current_location` | Mutable path in the Drive collection. |
| `counties` | Coverage (dc:coverage). Semicolon-separated. |
| `people` | `Name (role)` entries, semicolon-separated (dc:contributor / names). The index People filter lists them as “Surname, Given,” sorted by surname. For an odd name, add `{sort_name: Surname, Given}` after the name (or role), or put the original name → that form in `catalog/people-sort.json`. |
| `enslaved_people` | Separate tag: names of enslaved people, semicolon-separated. Leave blank rather than guess. |
| `places` | Place labels; matched to the glossary (dc:coverage). |
| `document_type` | Controlled list in `settings/document-types.json` (dc:type). Extend the list there. |
| `subject` | dc:subject. |
| `date`, `date_sortable`, `date_certainty` | dc:date. |
| `era` | Filled automatically from `date_sortable`. |
| `era_override` | If set, used instead of the automatic era. |
| `source` | dc:source. |
| `rights` | dc:rights. |
| `credit_line` | Credit shown on the page. |
| `status` | `draft` (Not Transcribed), `unverified` (Transcribed, unverified), or `verified` (Transcribed). Use `unverified` for a draft transcription that has not been checked yet. |
| `anomalies`, `notes` | Research notes. |
| `images` | JSON list of `{role, original, alt, label}` for front/back/multi-page. Filled from `originals/<id>/` on build. |
| `transcription_file` | Optional path under `catalog/`, e.g. a diplomatic HTML transcription. |

Era ranges are in `settings/eras.json` and can be edited there:

Colonial (before 1783), Early Republic (1783–1800), Jeffersonian (1801–1828), Jacksonian (1829–1849), Antebellum (1850s) (1850–1860), Civil War (1861–1865), Reconstruction (1866–1877), Gilded Age (1878–1913), World Wars (1914–1945), Postwar (1946–).

## Editions and site settings (`settings/site.json`)

One engine builds more than one edition. Per-edition options live in the site settings file; build another edition with `python3 scripts/build.py --site-config settings/site-gchs.json --dist dist-gchs`.

| Key | NRG edition | Meaning |
| --- | --- | --- |
| `link_family_pages` | `true` | `true`: names in transcriptions that link to NRG family pages stay links (rewritten to relative paths, e.g. `../../families/lybrook.html`). `false` (use for the GCHS edition): every person name is plain text, with no link and no “page not built yet” toast; the People list still highlights names. |
| `family_pages_base` | `https://newrivergenealogy.org/` | Links starting with this are rewritten to relative paths when `link_family_pages` is `true`. |
| `site_stylesheets` | `["../css.css", "../site-width.css"]` | Site stylesheets linked before `css/viewer.css`, relative to the viewer’s top folder (`/doc-viewer/`). Leave the list empty for an edition with no site stylesheet; the build then ships `css/standalone.css`, a local `darkmode.js`, and the background image. |
| `site_scripts` | `["../darkmode.js"]` | Site scripts (the dark-mode toggle). |
| `site_home_href`, `site_home_label` | `../index.html` | Home link in the breadcrumb and footer. |
| `site_banner_image`, `site_banner_alt` | `../images/nrha.png` | Site banner shown above the viewer header. Empty means no banner. |
| `site_footer_image`, `site_favicon` | `../images/footer.png`, `../images/favicon.ico` | Footer divider image and favicon. |
| `viewer_index_label` | `Historic Documents` | Heading and breadcrumb label for the index. |

All links in generated pages are relative, so the folder can be placed at `/doc-viewer/` (or elsewhere) without changes.

## Site stylesheet

At `newrivergenealogy.org/doc-viewer/` the viewer links the site’s own stylesheet instead of a copy: `../css.css` (Garamond, autumn background, red links with blue hover, dark-mode rules, toggle button) and `../site-width.css` (`.page-container`: 90% wide, 1080px maximum). `css/viewer.css` holds only what the viewer adds: the scan stage and magnifier, status badges, era banners, transcription, side boxes, glossary and the index. The panel behind the content mirrors the site’s content table (near-white fill, 2px border; dark gray in dark mode), and the header and footer use the site banner (`images/nrha.png`) and footer divider (`images/footer.png`).

## Dark mode

The site reuses New River Genealogy’s toggle: `html.dark`, `localStorage` key `theme`, and the device preference when nothing is saved. That key is shared across folders, so a visitor who already chose a mode on newrivergenealogy.org keeps it here.

Viewer colors are CSS variables with a dark set in `static/css/viewer.css`. Document scans, era art, and thumbnails are **never** darkened or inverted (the live site’s `html.dark img { filter: brightness(0.88) }` is overridden for those images).

The dark rules and the toggle come from the live site (`css.css` and `darkmode.js`, linked as `../css.css` and `../darkmode.js`). There is no separate `darkmode.css` on the site. An edition with no site stylesheet uses `css/standalone.css` and `js/darkmode.js`, which carry the same rules.

## Layout of this folder

```
settings/          eras, document types, site options
catalog/           engine catalog and optional transcriptions
glossary/          places, people, and terms.json (transcription pop-ups)
originals/         full-size scans (not deployed)
templates/         document and index HTML
static/            CSS, JS, fonts, placeholder era art
scripts/build.py   the one build command
scripts/preview.py local preview at /doc-viewer/ with the shared site files
dist/              generated site (rebuildable)
```


## Sorting scans into originals/

`scripts/sort_scans.py` copies (it never moves or overwrites) JPEGs and other image files from a sleeve-folder archive into `originals/<document-id>/`, named `01-front.jpg`, `02-back.jpg`, or `NN-page.jpg`. It uses `current_location` in `catalog/catalog.csv`, together with the document id. A dry run is the default; pass `--apply` to copy. The script writes a CSV report of copies, unmatched catalog rows, leftover scans, and ambiguous cases (for example a sleeve of unnumbered images shared by more than one row).

```bash
python3 scripts/sort_scans.py
python3 scripts/sort_scans.py --source /path/to/archive --dest /path/to/nrg/originals
python3 scripts/sort_scans.py --apply --report sort_scans-report.csv
```

Defaults: source `/home/brian/Desktop/Giles Historical Documents`; destination `/home/brian/Downloads/nrg-gchs/nrg/originals`, or `originals/` next to this folder if that path does not exist. Both can be overridden. The script uses the Python standard library only.

## Placeholders in this pass

- Era banner art (simple SVG icons, labelled “Placeholder era art”).
- Courthouse glossary thumbnail (a silhouette, not a historic photograph).
- The index lists every document at once (no 50-document cap). Thumbnails are `loading="lazy"` and `decoding="async"` with width and height attributes, so the browser reserves their space and fetches them only as they scroll into view. A “Show more” button can be added later if the list ever feels slow.
- Documents with no file in `originals/` still get a page with a “no scan” placeholder (see B3B-I005 in the sample).
- Front-only documents show a “Back not scanned” note and no flip button.
