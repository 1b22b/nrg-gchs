# NRG and GCHS historical document viewer

- `nrg/`: the New River Genealogy version (engine, catalog, glossary, settings, templates).
- `gchs/`: the Giles County Historical Society version (coming later).
- `index.html`, `css/`, `images/`: the GCHS Online Collections landing page, served at https://gileshistory.org/ by GitHub Pages from the root of `main`. The `CNAME` file holds the domain; `.nojekyll` makes Pages serve the files as they are.

Full-size scans (`nrg/originals/<id>/`), the built site (`nrg/dist/`), and screenshots are not stored here.
See `nrg/README.md` for how to add documents and rebuild the site.

## Everyday commands

    git pull                      # get the latest changes before you edit
    git add -A
    git commit -m "What changed"
    git push                      # share your changes

## GCHS document viewer (gileshistory.org/doc-viewer/)

Built from the same catalog with the GCHS settings and committed, because GitHub Pages serves the repo as is:

    cd nrg
    python3 scripts/build.py --all --site-config ../gchs/settings/site.json --dist ../doc-viewer

Web copies of scans go in `doc-viewer/images/web/` and thumbnails in `doc-viewer/images/thumbs/`,
named `<doc id>-<NN>-<role>.jpg` (for example `B1-S01-I01-01-front.jpg`). The build makes them from
`nrg/originals/<doc id>/` and skips any that are already up to date.
