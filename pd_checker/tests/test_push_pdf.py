# =============================================================================
# push --pdf: one compiled PDF per ready item instead of loose scans
# =============================================================================

import json
from pathlib import Path
from unittest import mock

from pd_checker.core import push


def _package(tmp_path: Path, title: str, make_pdf: bool) -> Path:
    folder = tmp_path / "Giornali"
    pd = folder / "pd_data" / "pdf"
    pd.mkdir(parents=True)
    if make_pdf:
        import img2pdf
        from PIL import Image

        jpg = folder / "s.jpg"
        Image.new("RGB", (4, 4)).save(jpg, "JPEG")
        (pd / f"{title}.pdf").write_bytes(img2pdf.convert([str(jpg)]))
    item = {
        "file": "Giornali/s.jpg",
        "upload": {"flag": "ready"},
        "commons_templates": ["{{PD-Italy}}"],
        "commons_categories": ["Category:Newspapers of Italy"],
        "extracted_facts": {
            "content_title": title,
            "reference_year": 1921,
            "images": ["Giornali/s.jpg"],
        },
        "information": {
            "description": "desc", "date": "1921", "source": "Archivio",
            "author": "anonymous", "permission": "",
        },
        "wikidata": {"statements": [{"property": "P180", "value": "Rieti", "qid": "Q13396", "status": "ok"}]},
    }
    (folder / "pubdom.json").write_text(
        json.dumps({"items": [item], "context": {"upload_prefix": "Archivio Vecchiarelli RietiGreccio"}}),
        encoding="utf-8",
    )
    return folder


def _no_credentials(monkeypatch):
    monkeypatch.setenv("PD_WM_OAUTH_TOKEN", "x")
    monkeypatch.setenv("PD_WM_CONTACT", "Test <t@example.com>")


def test_push_pdf_dry_run_plans_one_pdf(tmp_path, capsys, monkeypatch):
    folder = _package(tmp_path, "La Fiamma, 30 ottobre 1921", make_pdf=True)
    _no_credentials(monkeypatch)
    rc = push.cmd_push([str(folder), "--pdf"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "[DRY-RUN] La Fiamma, 30 ottobre 1921.pdf" in out
    # The loose scan must NOT be planned in pdf mode.
    assert "(retro)" not in out
    # SDC preview line mentions the PDF.
    assert "[SDC] La Fiamma, 30 ottobre 1921.pdf" in out
    # Owner directive 2026-12-02: no archive prefix glued to PDF names
    # (the header may still show the resolved prefix for the legacy scheme).
    assert "[DRY-RUN] Archivio" not in out
    assert "[SDC] Archivio" not in out


def test_push_pdf_skip_when_pdf_missing(tmp_path, capsys, monkeypatch):
    folder = _package(tmp_path, "La Fiamma, 30 ottobre 1921", make_pdf=False)
    _no_credentials(monkeypatch)
    rc = push.cmd_push([str(folder), "--pdf"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "PDF non trovato" in out
    assert "[DRY-RUN]" not in out
