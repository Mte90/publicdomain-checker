# This file is part of Public Domain Checker for Wiki Commons
# <https://github.com/Mte90/publicdomain-checker>.
# Written in 2026 by Daniele Scasciafratte.
#
# To the extent possible under law, the author(s) have dedicated all
# copyright and related and neighboring rights to this software to the
# public domain worldwide. This software is distributed without any
# warranty.
#
# You should have received a copy of the CC0 Public Domain Dedication
# along with this software. If not, see
# <https://creativecommons.org/publicdomain/zero/1.0/>.
#
# SPDX-FileCopyrightText: 2026 Daniele Scasciafratte
# SPDX-License-Identifier: CC0-1.0

"""Compile the scans of each package item into a single PDF.

Newspaper and booklet flow: an item is one issue/document with N page
scans; Commons and the it.wikisource Index want ONE PDF per work, not
loose JPGs. This module reads pd_data/facts.json and emits
pd_data/pdf/<safe content title>.pdf for every item, embedding the
scans losslessly in the declared order (img2pdf, JPEG passthrough).
"""

from __future__ import annotations

import json
import re
from pathlib import Path


def safe_name(title: str) -> str:
    """MediaWiki-compatible title fragment for file basenames."""
    cleaned = re.sub(r'[<>:"/\\|?*#@\[\]{}]', "", title)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned


def _downscaled_copy(path: Path, max_long_side: int, quality: int, tmp_dir: Path) -> str:
    """Return a JPEG copy of `path` whose long side is capped, for size-limited PDFs.

    Commons caps uploads at 100 MB: scans straight off the camera (~4400 px,
    ~7 MB/page) blow past it on long books. ~3000 px on the long side reads as
    ~300 dpi on a typical book page, which is the Wikisource proofreading
    standard. Originals on disk are never touched.
    """
    from PIL import Image, ImageOps

    out = tmp_dir / f"{path.stem}_ds.jpg"
    if out.exists():
        return str(out)
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if max(im.size) > max_long_side:
            scale = max_long_side / max(im.size)
            im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
        im.save(out, "JPEG", quality=quality, optimize=True)
    return str(out)


def build_pdfs(folder: str, only_ready: bool = False, downscale: int | None = None) -> int:
    """Create one PDF per facts item under <folder>/pd_data/pdf/.

    Args:
        folder: package folder containing pd_data/facts.json.
        only_ready: restrict to items whose pubdom upload flag is ready.
        downscale: if set, cap each page's long side at this many pixels
            (JPEG quality 85) before embedding — use ~3000 for the Commons
            100 MB limit. Original scans are not modified.

    Returns:
        Number of PDFs written.
    """
    import img2pdf

    root = Path(folder)
    facts_path = root / "pd_data" / "facts.json"
    if not facts_path.exists():
        print(f"ERROR: {facts_path} not found — run the pipeline first", flush=True)
        raise SystemExit(1)
    items = json.loads(facts_path.read_text(encoding="utf-8"))

    pubdom_path = root / "pubdom.json"
    pubdom: dict = {}
    if pubdom_path.exists():
        pubdom = json.loads(pubdom_path.read_text(encoding="utf-8"))
    flags = {i["file"]: i.get("upload", {}).get("flag") for i in pubdom.get("items", [])}

    out_dir = root / "pd_data" / "pdf"
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = root / "pd_data" / "pdf" / "_downscaled"
    if downscale:
        tmp_dir.mkdir(parents=True, exist_ok=True)

    written = 0
    for item in items:
        if only_ready and flags.get(item["file"]) != "ready":
            continue
        images = [img.split("/", 1)[-1] for img in item.get("images", [])]
        paths = []
        for img in images:
            p = Path(folder) / img
            if not p.exists():
                p = Path(img)
            if not p.exists():
                p = Path(folder) / Path(img).name
            if p.exists():
                paths.append(_downscaled_copy(p, downscale, 85, tmp_dir) if downscale else str(p))
        if not paths:
            print(f"SKIP {item['file']}: no scans found on disk", flush=True)
            continue
        title = item.get("content_title") or item["set_id"]
        dest = out_dir / f"{safe_name(title)}.pdf"
        with open(dest, "wb") as fh:
            fh.write(img2pdf.convert(paths))
        written += 1
        size_mb = dest.stat().st_size / (1024 * 1024)
        print(f"[pdf] {dest} ({len(paths)} pagine, {size_mb:.0f} MB{' ricampionato' if downscale else ''})", flush=True)
    return written


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Compile each item's scans into pd_data/pdf/<title>.pdf"
    )
    parser.add_argument("folder", help="Package folder (e.g. Giornali)")
    parser.add_argument(
        "--only-ready",
        action="store_true",
        help="Only items whose pubdom upload flag is ready",
    )
    parser.add_argument(
        "--downscale",
        type=int,
        metavar="PX",
        default=None,
        help="Cap each page's long side at PX pixels (JPEG q85) before embedding — use 3000 (~300 dpi) to stay under the Commons 100 MB limit; originals untouched",
    )
    args = parser.parse_args(argv)
    written = build_pdfs(args.folder, only_ready=args.only_ready, downscale=args.downscale)
    print(f"[pdf] {written} PDF compilati", flush=True)
    return 0
