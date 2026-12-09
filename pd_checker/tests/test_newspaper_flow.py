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

# =============================================================================
# Newspaper/periodical flow: pdf compilation + it.wikisource Index export
# =============================================================================

import json
from pathlib import Path

from pd_checker.core import newspdf, wikisource


def _tiny_jpeg(path: Path) -> None:
    """Small valid JPEG via PIL (img2pdf embeds it as-is)."""
    from PIL import Image

    Image.new("RGB", (8, 8), color=(120, 120, 120)).save(path, "JPEG")


def _fixture_package(tmp_path: Path) -> Path:
    folder = tmp_path / "Giornali"
    scans = folder / "scans"
    scans.mkdir(parents=True)
    for name in ("1.jpg", "2.jpg", "3.jpg"):
        _tiny_jpeg(scans / name)
    pd = folder / "pd_data"
    pd.mkdir()
    items = [
        {
            "file": "Giornali/scans/1.jpg",
            "set_id": "1",
            "images": ["Giornali/scans/1.jpg", "Giornali/scans/2.jpg", "Giornali/scans/3.jpg"],
            "content_title": "La Fiamma, 30 ottobre 1921",
            "reference_year": 1921,
            "visible_text_lang": "it",
        }
    ]
    (pd / "facts.json").write_text(json.dumps(items), encoding="utf-8")
    (pd / "context.json").write_text(
        json.dumps({"upload_prefix": "Archivio Vecchiarelli RietiGreccio",
                    "provenance": "Archivio di Daniele Scasciafratte"}),
        encoding="utf-8",
    )
    return folder


def test_pdf_compiles_item_scans(tmp_path):
    folder = _fixture_package(tmp_path)
    written = newspdf.build_pdfs(str(folder))
    assert written == 1
    out = folder / "pd_data" / "pdf" / "La Fiamma, 30 ottobre 1921.pdf"
    assert out.exists()
    assert out.stat().st_size > 100


def test_pdf_downscale_caps_page_size(tmp_path):
    """--downscale caps each page's long side; originals stay untouched."""
    from PIL import Image

    big = tmp_path / "1.jpg"
    Image.new("RGB", (4000, 3000), color=(90, 90, 90)).save(big, "JPEG")
    pd = tmp_path / "pd_data"
    pd.mkdir()
    facts = [{
        "file": "X/1.jpg", "set_id": "1", "images": ["X/1.jpg"],
        "content_title": "Libro grande", "reference_year": 1900,
    }]
    (pd / "facts.json").write_text(json.dumps(facts), encoding="utf-8")

    written = newspdf.build_pdfs(str(tmp_path), downscale=3000)
    assert written == 1
    out = tmp_path / "pd_data" / "pdf" / "Libro grande.pdf"
    assert out.exists() and out.stat().st_size > 100
    with Image.open(big) as im:
        assert im.size == (4000, 3000)  # original untouched
    ds = tmp_path / "pd_data" / "pdf" / "_downscaled" / "1_ds.jpg"
    with Image.open(ds) as im:
        assert max(im.size) == 3000


def test_wikisource_index_grammar(tmp_path):
    folder = _fixture_package(tmp_path)
    items = json.loads((folder / "pd_data" / "facts.json").read_text(encoding="utf-8"))
    ctx = json.loads((folder / "pd_data" / "context.json").read_text(encoding="utf-8"))
    text = wikisource.build_index_wikitext(items[0], ctx)
    assert "{{:MediaWiki:Proofreadpage_index_template" in text
    # NomePagina = Commons file base without .pdf extension — bare title,
    # no archive prefix (owner directive 2026-12-02)
    assert "|NomePagina=La Fiamma, 30 ottobre 1921" in text
    assert "Archivio Vecchiarelli" not in text
    assert "|Anno=1921" in text
    assert "|Lingua=italiano" in text
    # Immagine = numeric cover page number
    assert "|Immagine=1" in text
    # Città = empty when unknown (no Rieti fallback)
    assert "|Città=" in text
    assert f"|Immagine={ctx['upload_prefix']} La Fiamma, 30 ottobre 1921.pdf" not in text
    assert "|Pagine=<pagelist />" in text
    assert "3 scansioni" in text


def test_wikisource_writes_local_file(tmp_path):
    folder = _fixture_package(tmp_path)
    (folder / "pubdom.json").write_text(
        json.dumps({"items": [{"file": "Giornali/scans/1.jpg", "upload": {"flag": "ready"}}]}),
        encoding="utf-8",
    )
    written = wikisource.build_indexes(str(folder), only_ready=True)
    assert written == 1
    dest = folder / "pd_data" / "wikisource" / "La Fiamma, 30 ottobre 1921.wiki"
    assert dest.exists()
    assert "Proofreadpage_index_template" in dest.read_text(encoding="utf-8")


def test_wikisource_emits_pages_with_transcription(tmp_path):
    folder = _fixture_package(tmp_path)
    (folder / "pubdom.json").write_text(
        json.dumps({"items": [{"file": "Giornali/scans/1.jpg", "upload": {"flag": "ready"}}]}),
        encoding="utf-8",
    )
    items = json.loads((folder / "pd_data" / "facts.json").read_text(encoding="utf-8"))
    per_page = {
        "Giornali/scans/1.jpg": "PAGINA UNO sommario del fascicolo",
        "Giornali/scans/2.jpg": "PAGINA DUE cronaca locale",
        "Giornali/scans/3.jpg": "PAGINA TRE pubblicita",
    }
    items[0]["ocr_texts"] = per_page
    (folder / "pd_data" / "facts.json").write_text(json.dumps(items), encoding="utf-8")
    written = wikisource.build_indexes(str(folder), only_ready=True)
    assert written == 1
    pages_dir = folder / "pd_data" / "wikisource" / "pages" / "La Fiamma, 30 ottobre 1921"
    for n, expected in ((1, "PAGINA UNO"), (2, "PAGINA DUE"), (3, "PAGINA TRE")):
        f = pages_dir / f"pagina_{n}.wiki"
        assert f.exists(), f"missing {f}"
        body = f.read_text(encoding="utf-8")
        assert expected in body
        assert '<pagequality level="1" />' in body
        assert "{{RigaIntestazione|" in body


def test_wikisource_skips_not_ready(tmp_path):
    folder = _fixture_package(tmp_path)
    (folder / "pubdom.json").write_text(
        json.dumps({"items": [{"file": "Giornali/scans/1.jpg", "upload": {"flag": "no"}}]}),
        encoding="utf-8",
    )
    written = wikisource.build_indexes(str(folder), only_ready=True)
    assert written == 0
