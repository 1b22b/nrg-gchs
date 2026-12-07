#!/usr/bin/env python3
"""Preview dist/ the way it will sit on newrivergenealogy.org.

The NRG edition links the real site stylesheet with relative paths (../css.css, ../darkmode.js,
../images/nrha.png ...), so dist/ only looks right when it sits one folder below the site root,
at /doc-viewer/. This script serves dist/ at http://127.0.0.1:8000/doc-viewer/ and serves the
shared site files from a local folder one level up.

Where the shared site files come from:
  * default: downloaded once from https://newrivergenealogy.org/ into preview-site/ (this folder
    is rebuildable and ignored by git);
  * --site-dir PATH: use an existing copy of the site root instead (for example your own website
    folder). Nothing is downloaded and nothing is written to it.

Usage:
    python3 scripts/preview.py                   # then open http://127.0.0.1:8000/doc-viewer/
    python3 scripts/preview.py --port 8765
    python3 scripts/preview.py --site-dir ~/Desktop/newrivergenealogy
    python3 scripts/preview.py --refresh         # download the shared site files again

Works with Python 3.6.
"""
import argparse
import os
import posixpath
import socketserver
import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler
from urllib.parse import unquote
from urllib.request import Request, urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
CACHE = os.path.join(ROOT, "preview-site")
LIVE = "https://newrivergenealogy.org/"
SITE_FILES = [
    "css.css",
    "site-width.css",
    "nav-donate.css",
    "darkmode.js",
    "fonts/Garamond1R.woff",
    "images/nrha.png",
    "images/footer.png",
    "images/favicon.ico",
    "images/autumn.jpg",
]


def download_site_files(refresh):
    os.makedirs(CACHE, exist_ok=True)
    for rel in SITE_FILES:
        dest = os.path.join(CACHE, *rel.split("/"))
        if os.path.exists(dest) and not refresh:
            continue
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        req = Request(LIVE + rel, headers={"User-Agent": "Mozilla/5.0 (doc-viewer preview)"})
        try:
            data = urlopen(req, timeout=60).read()
        except Exception as exc:  # network trouble: say which file and stop
            sys.exit("Could not download {}{}: {}\nUse --site-dir PATH with a local copy of the site instead.".format(LIVE, rel, exc))
        with open(dest, "wb") as fh:
            fh.write(data)
        print("  fetched", rel)
    return CACHE


def make_handler(site_dir):
    class Handler(SimpleHTTPRequestHandler):
        def translate_path(self, path):
            path = path.split("?", 1)[0].split("#", 1)[0]
            path = posixpath.normpath(unquote(path))
            parts = [p for p in path.split("/") if p and p not in (os.curdir, os.pardir)]
            if parts and parts[0] == "doc-viewer":
                base, parts = DIST, parts[1:]
            else:
                base = site_dir
            return os.path.join(base, *parts) if parts else base

        def do_GET(self):
            if self.path in ("", "/"):
                self.send_response(302)
                self.send_header("Location", "/doc-viewer/")
                self.end_headers()
                return
            SimpleHTTPRequestHandler.do_GET(self)

    return Handler


class Threaded(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True


def main():
    ap = argparse.ArgumentParser(description="Serve dist/ at /doc-viewer/ next to the shared NRG site files")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--site-dir", help="Existing copy of the site root (css.css, darkmode.js, images/ ...)")
    ap.add_argument("--refresh", action="store_true", help="Download the shared site files again")
    args = ap.parse_args()

    if not os.path.isdir(DIST):
        sys.exit("dist/ not found. Run: python3 scripts/build.py")
    if args.site_dir:
        site_dir = os.path.abspath(os.path.expanduser(args.site_dir))
        if not os.path.isfile(os.path.join(site_dir, "css.css")):
            sys.exit("{} does not look like the site root (no css.css).".format(site_dir))
    else:
        site_dir = download_site_files(args.refresh)
    print("Serving dist/ at http://127.0.0.1:{}/doc-viewer/ (site files from {})".format(args.port, site_dir))
    print("Press Ctrl+C to stop.")
    server = Threaded(("127.0.0.1", args.port), make_handler(site_dir))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
