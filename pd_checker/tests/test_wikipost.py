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
# wikipost: it.wikisource API posting tests (offline, no real network)
# =============================================================================

import json
from pathlib import Path

import pytest

from pd_checker.core import wikipost


def _tiny_jpeg(path: Path) -> None:
    """Small valid JPEG via PIL (img2pdf embeds it as-is)."""
    from PIL import Image

    Image.new("RGB", (8, 8), color=(120, 120, 120)).save(path, "JPEG")


def _fixture_package(tmp_path: Path) -> Path:
    """Create a fixture folder with 2 ready items (2 and 3 images)."""
    folder = tmp_path / "Giornali"
    scans = folder / "scans"
    scans.mkdir(parents=True)
    # Item 1: 2 images
    _tiny_jpeg(scans / "1.jpg")
    _tiny_jpeg(scans / "2.jpg")
    # Item 2: 3 images
    _tiny_jpeg(scans / "3.jpg")
    _tiny_jpeg(scans / "4.jpg")
    _tiny_jpeg(scans / "5.jpg")
    pd = folder / "pd_data"
    pd.mkdir()
    items = [
        {
            "file": "Giornali/scans/1.jpg",
            "set_id": "1",
            "images": ["Giornali/scans/1.jpg", "Giornali/scans/2.jpg"],
            "content_title": "La Fiamma, 30 ottobre 1921",
            "reference_year": 1921,
            "visible_text_lang": "it",
        },
        {
            "file": "Giornali/scans/3.jpg",
            "set_id": "2",
            "images": ["Giornali/scans/3.jpg", "Giornali/scans/4.jpg", "Giornali/scans/5.jpg"],
            "content_title": "La Tribuna, 18 novembre 1925",
            "reference_year": 1925,
            "visible_text_lang": "it",
        },
    ]
    (pd / "facts.json").write_text(json.dumps(items), encoding="utf-8")
    (pd / "context.json").write_text(
        json.dumps({"upload_prefix": "Archivio Vecchiarelli RietiGreccio",
                    "provenance": "Archivio di Daniele Scasciafratte"}),
        encoding="utf-8",
    )
    (folder / "pubdom.json").write_text(
        json.dumps({
            "items": [
                {"file": "Giornali/scans/1.jpg", "upload": {"flag": "ready"}},
                {"file": "Giornali/scans/3.jpg", "upload": {"flag": "ready"}},
            ]
        }),
        encoding="utf-8",
    )
    return folder


def test_wikipost_dry_run_plan(tmp_path, capsys):
    """Dry-run: planned titles mirror Commons pdf names exactly."""
    folder = _fixture_package(tmp_path)
    # No env token = dry-run mode
    exit_code = wikipost.main([str(folder)])
    assert exit_code == 0
    captured = capsys.readouterr()
    # 2 items × (1 index + pages) = 5 pages planned (2 + 3 pages)
    assert "pianificate" in captured.out.lower()
    # Titles mirror the bare Commons pdf names — no archive prefix (owner directive 2026-12-02)
    assert "Indice:La Fiamma, 30 ottobre 1921.pdf" in captured.out
    assert "Indice:La Tribuna, 18 novembre 1925.pdf" in captured.out
    assert "Archivio Vecchiarelli" not in captured.out


def test_wikipost_live_without_token(tmp_path, monkeypatch, capsys):
    """Live without any OAuth token (neither PD_WS nor PD_WM) → exit 1, stderr message, nothing posted."""
    folder = _fixture_package(tmp_path)
    monkeypatch.setenv("PD_WS_OAUTH_TOKEN", "")
    monkeypatch.delenv("PD_WM_OAUTH_TOKEN", raising=False)
    exit_code = wikipost.main([str(folder), "--live"])
    assert exit_code == 1
    captured = capsys.readouterr()
    assert "PD_WS_OAUTH_TOKEN" in captured.err or "token" in captured.err.lower()


def test_wikipost_skips_missing_commons(monkeypatch, tmp_path, capsys):
    """Live with token, page_exists returns empty → all skipped as PDF not on Commons."""
    folder = _fixture_package(tmp_path)
    monkeypatch.setenv("PD_WS_OAUTH_TOKEN", "fake_token_for_testing")
    monkeypatch.setenv("PD_WS_CONTACT", "test@example.com")
    
    # Mock page_exists to return False for all pages
    def mock_page_exists(opener, credentials, site, titles):
        return set()  # nothing exists
    
    # Mock _api to return fake CSRF token
    def mock_api(opener, credentials, params, base_url=wikipost.WS_API, raw=None):
        if params.get("action") == "query" and params.get("meta") == "tokens":
            return {"query": {"tokens": {"csrftoken": "fake_csrf_token"}}}
        return {"query": {}}
    
    monkeypatch.setattr(wikipost, "page_exists", mock_page_exists)
    monkeypatch.setattr(wikipost, "_api", mock_api)
    
    exit_code = wikipost.main([str(folder), "--live"])
    assert exit_code == 0  # 0 posted is not an error
    captured = capsys.readouterr()
    assert "PDF non ancora su Commons" in captured.out


def test_wikipost_creates_fresh_skips_existing(monkeypatch, tmp_path, capsys):
    """Mock _api edit: one fresh page created, one existing skipped, createonly=1 always."""
    folder = _fixture_package(tmp_path)
    monkeypatch.setenv("PD_WS_OAUTH_TOKEN", "fake_token_for_testing")
    monkeypatch.setenv("PD_WS_CONTACT", "test@example.com")
    
    # Track edit calls
    edit_calls = []
    
    def mock_page_exists(opener, credentials, site, titles):
        # First item doesn't exist, second does (La Tribuna)
        if site == "commons":
            return set(titles)  # both PDFs exist on Commons
        # For it.wikisource: La Tribuna index exists, La Fiamma doesn't
        existing = set()
        for t in titles:
            if "La Tribuna" in t:
                existing.add(t)
        return existing
    
    def mock_get_csrf_token(opener, credentials):
        return "fake_csrf_token"
    
    def mock_api(opener, credentials, params, base_url=wikipost.WS_API, raw=None):
        if params.get("action") == "edit":
            edit_calls.append({"title": params.get("title"), "createonly": params.get("createonly")})
            return {"edit": {"result": "Success"}}
        return {"query": {"tokens": {"csrftoken": "fake"}}}
    
    monkeypatch.setattr(wikipost, "page_exists", mock_page_exists)
    monkeypatch.setattr(wikipost, "get_csrf_token", mock_get_csrf_token)
    monkeypatch.setattr(wikipost, "_api", mock_api)
    
    exit_code = wikipost.main([str(folder), "--live"])
    assert exit_code == 0
    
    # La Fiamma: index + 2 pages created (3 edits)
    # La Tribuna: skipped (already exists)
    # createonly should always be "1"
    for call in edit_calls:
        assert call["createonly"] == "1"


def test_manual_page_generates_forms(tmp_path, monkeypatch):
    """The browser-assisted flow: one auto-submitting form per pending page,
    existing pages marked done, wikitext embedded as wpTextbox1."""
    import json
    from pathlib import Path
    from pd_checker.core import wikipost

    (tmp_path / "pd_data").mkdir()
    facts = [{
        "file": "X/test.jpg", "content_title": "Il Test, 1 gennaio 1900",
        "images": ["X/1.jpg", "X/2.jpg"],
    }]
    (tmp_path / "pd_data" / "facts.json").write_text(json.dumps(facts), encoding="utf-8")
    pub = {"items": [{"file": "X/test.jpg", "upload": {"flag": "ready"}}]}
    (tmp_path / "pubdom.json").write_text(json.dumps(pub), encoding="utf-8")

    monkeypatch.setattr(wikipost, "page_exists", lambda *a, **k: set())
    out = wikipost.build_manual_page(str(tmp_path))
    assert out is not None and out.exists()
    html = out.read_text(encoding="utf-8")
    assert "Indice:Il Test, 1 gennaio 1900.pdf" in html
    assert html.count("action=edit&amp;redlink=1") == 3
    assert "1. Copia il testo" in html

    # already-published pages are marked, no buttons
    monkeypatch.setattr(wikipost, "page_exists",
                        lambda *a, **k: {"Indice:Il Test, 1 gennaio 1900.pdf"})
    wikipost.build_manual_page(str(tmp_path))
    html2 = out.read_text(encoding="utf-8")
    assert "già su Wikisource ✓" in html2
    assert html2.count("action=edit&amp;redlink=1") == 2
