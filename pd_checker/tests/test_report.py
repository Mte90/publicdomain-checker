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

def test_dashboard_natural_file_order():
    """Within a status group, files sort naturally: 2 before 10, never
    the lexicographic 1, 10, 11, 2 sequence the owner hit while browsing."""
    from pd_checker.core.report import _sort_key

    items = [
        {"status": "public_domain", "file": "Varie/1.png"},
        {"status": "public_domain", "file": "Varie/10.png"},
        {"status": "public_domain", "file": "Varie/2.png"},
        {"status": "uncertain", "file": "Varie/20.png"},
    ]
    ordered = [it["file"] for it in sorted(items, key=_sort_key)]
    assert ordered == ["Varie/20.png", "Varie/1.png", "Varie/2.png", "Varie/10.png"]


def test_dashboard_filters_use_has_selectors():
    """Filters work with the inputs inside .main-content: exclusion rules via
    :has() — the old sibling (~) selectors never matched this DOM and the
    filter clicks did nothing (owner report 2026-11-27)."""
    from pd_checker.core import report

    html = report._generate_html([], None, {}, {}, "pd-only")
    assert ":has(#filter-status-public_domain:checked) .card:not(.filter-status-public_domain)" in html
    assert "~ .main-content" not in html


def test_sidebar_nav_delegated_scroll():
    """Sidebar links scroll via scrollIntoView: plain hash anchors did not
    scroll to the cards (owner report 2026-11-27) — the JS handler works in
    every scroll container and updates the hash without firing hashchange."""
    from pd_checker.core import report

    html = report._generate_html([], None, {}, {}, "pd-only")
    assert "closest('.nav-item')" in html
    assert "target.scrollIntoView({ behavior: 'smooth', block: 'start' })" in html
    assert "['filter-status-all', 'filter-upload-all']" in html


def test_ocr_lookup_uses_full_key_then_basename():
    """OCR per-side lookup tries the full images-list key first (folder-prefixed),
    then basename — mirrors wikisource.py contract. When ocr_texts keys are
    FOLDER-PREFIXED (e.g. 'Giornali/La-Fiamma/1.jpg'), the per-side 'trascrizione OCR'
    block MUST render instead of falling back to 'Trascrizione visione'."""
    from pd_checker.core import report

    verdicts = [
        {
            "file": "Giornali/La-Fiamma/test.jpg",
            "status": "public_domain",
            "confidence": "high",
            "extracted_facts": {
                "images": ["Giornali/La-Fiamma/1.jpg", "Giornali/La-Fiamma/2.jpg"],
                "ocr_texts": {
                    "Giornali/La-Fiamma/1.jpg": "OCR testo pagina 1",
                    "Giornali/La-Fiamma/2.jpg": "OCR testo pagina 2",
                },
                "visible_text": "Testo della visione",
            },
            "upload": {"flag": "ready"},
        }
    ]
    html = report._generate_html(verdicts, None, {}, {}, "strict")
    
    # Both pages should have 'trascrizione OCR' blocks (not just 'Trascrizione visione')
    assert "trascrizione OCR" in html
    assert html.count("trascrizione OCR") == 2
    # The vision transcription fallback should still exist
    assert "Trascrizione visione" in html


def test_flusso_giornali_block_with_pdf_artifact():
    """When a compiled PDF exists under pd_data/pdf/, the 'Flusso giornali' block
    renders with PDF ✓. Items without artifacts must NOT show the block."""
    import tempfile
    import os
    from pathlib import Path
    from pd_checker.core import report
    
    # Create a temp directory structure with a PDF file
    with tempfile.TemporaryDirectory() as tmpdir:
        folder_prefix = "Giornali"
        pdf_dir = Path(tmpdir) / folder_prefix / "pd_data" / "pdf"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        
        # Create an empty PDF file
        pdf_file = pdf_dir / "La Tribuna, 18 novembre 1925.pdf"
        pdf_file.touch()
        
        # Change to temp dir so relative paths work
        old_cwd = os.getcwd()
        os.chdir(tmpdir)
        try:
            verdicts = [
                {
                    "file": f"{folder_prefix}/test.jpg",
                    "content_title": "La Tribuna, 18 novembre 1925",
                    "status": "public_domain",
                    "confidence": "high",
                    "extracted_facts": {
                        "images": [f"{folder_prefix}/1.jpg", f"{folder_prefix}/2.jpg"],
                    },
                    "upload": {"flag": "ready"},
                }
            ]
            html = report._generate_html(verdicts, None, {}, {}, "strict")
            
            # Block should render with PDF checkmark
            assert "Flusso giornali" in html
            assert "PDF compilato:" in html
            assert '<span class="flusso-check ok">✓</span>' in html
            assert "La Tribuna, 18 novembre 1925.pdf" in html
        finally:
            os.chdir(old_cwd)


def test_flusso_giornali_block_without_artifacts():
    """Items without newspaper artifacts (no PDF, no .wiki) must NOT render
    the 'Flusso giornali' block — plain single-document packages stay unchanged."""
    from pd_checker.core import report
    
    verdicts = [
        {
            "file": "Varie/single.jpg",
            "status": "public_domain",
            "confidence": "high",
            "extracted_facts": {
                "images": ["Varie/single.jpg"],
            },
            "upload": {"flag": "ready"},
        }
    ]
    html = report._generate_html(verdicts, None, {}, {}, "strict")
    
    # Block should NOT render - check for the heading in body, not CSS
    assert '<h4 class="block-title">Flusso giornali</h4>' not in html
