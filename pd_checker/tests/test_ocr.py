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

"""OCR subcommand tests — network mocked, no real API calls."""

import io
import json

import pytest
from PIL import Image

from pd_checker.core import ocr


def _fake_response(text):
    return {"choices": [{"message": {"content": text}}]}


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "pd_data").mkdir()
    Image.new("RGB", (10, 10), "white").save(tmp_path / "a.png")
    facts = [
        {
            "file": tmp_path.name + "/a.png",
            "images": [tmp_path.name + "/a.png"],
        }
    ]
    (tmp_path / "pd_data" / "facts.json").write_text(json.dumps(facts), encoding="utf-8")
    return tmp_path


def test_missing_api_key_exits_2(folder, monkeypatch):
    monkeypatch.delenv("PD_OCR_API_KEY", raising=False)
    monkeypatch.delenv("REGOLOAI_OPENCODE_API_KEY", raising=False)
    assert ocr.main([str(folder)]) == 2


def test_apply_writes_ocr_texts(folder, monkeypatch):
    monkeypatch.setenv("PD_OCR_API_KEY", "test-key")

    def fake_post(payload, api_key, base_url, timeout):
        assert payload["model"] == ocr.DEFAULT_MODEL
        assert "data:image/jpeg;base64," in payload["messages"][0]["content"][0]["image_url"]["url"]
        return _fake_response("riga uno|riga due")

    monkeypatch.setattr(ocr, "_post", fake_post)
    assert ocr.main([str(folder), "--apply"]) == 0
    facts = json.loads((folder / "pd_data" / "facts.json").read_text(encoding="utf-8"))
    assert facts[0]["ocr_texts"] == {folder.name + "/a.png": "riga uno|riga due"}


def test_unclaimed_file_refused(folder, monkeypatch):
    monkeypatch.setenv("PD_OCR_API_KEY", "test-key")
    assert ocr.main([str(folder), "--file", "ghost.png"]) == 1


def test_failure_reported_and_nothing_applied(folder, monkeypatch):
    monkeypatch.setenv("PD_OCR_API_KEY", "test-key")

    def fake_post(payload, api_key, base_url, timeout):
        raise RuntimeError("HTTP 413 da test: payload troppo grande")

    monkeypatch.setattr(ocr, "_post", fake_post)
    assert ocr.main([str(folder), "--apply"]) == 1
    facts = json.loads((folder / "pd_data" / "facts.json").read_text(encoding="utf-8"))
    assert "ocr_texts" not in facts[0]


def test_tiles_small_image_is_single(folder):
    """A small scan (under the band budget) stays whole: one tile, no crop."""
    tiles = ocr._tiles(folder / "a.png")
    assert len(tiles) == 1


def test_tiles_tall_page_splits_into_bands(tmp_path):
    """A tall newspaper page splits into full-width vertical bands with overlap:
    every band keeps the full width, and neighbouring bands overlap so a line
    cut at one boundary is complete in the next."""
    from PIL import Image
    page = tmp_path / "page.jpg"
    Image.new("RGB", (2731, 3374), "white").save(page, format="JPEG")
    tiles = ocr._tiles(page)
    assert len(tiles) >= 2
    decoded = [Image.open(io.BytesIO(t)) for t in tiles]
    try:
        assert all(img.size[0] == 2731 for img in decoded)  # full width preserved
        assert decoded[0].size[1] > 3374 // len(tiles) - ocr._TILE_OVERLAP
        total = sum(img.size[1] for img in decoded)
        assert total > 3374  # overlap makes the sum exceed the page height
    finally:
        for img in decoded:
            img.close()


def test_transcription_strips_markdown_artifacts():
    """The vision model emits bold/heading markdown despite the prompt —
    it must never reach Wikisource wikitext."""
    response = {"choices": [{"message": {"content": "## Titolo\n\n**I DAGNI PARLAMENTARI** — testo" }}]}
    text = ocr._transcription(response)
    assert "**" not in text
    assert "##" not in text
    assert "Titolo" in text
    assert "I DAGNI PARLAMENTARI" in text


def test_transcription_strips_foreign_script_glyphs():
    """The vision model splices CJK/cyrillic/arabic glyphs where print is
    unreadable (live-verified on the Giornali corpus) — the honest mark is
    [illegibile], never alien glyphs in a 1920s Italian newspaper."""
    response = {"choices": [{"message": {"content": "in queste liteずれ per convinzione e poi срочно في البيت"}}]}
    text = ocr._transcription(response)
    assert "ず" not in text and "ср" not in text and "في" not in text
    # 2 markers: one for ずれ, one for the collapsed срочно/في/البيت run
    assert text.count("[illegibile]") == 2
    assert "in queste lite" in text


def test_transcription_collapses_illegibile_runs():
    """Fully unreadable areas emit [illegibile]—[illegibile]，[illegibile]
    chains — one marker is the honest form."""
    response = {"choices": [{"message": {"content": "testo leggibile [illegibile]—[illegibile]，[illegibile] poi altro"}}]}
    text = ocr._transcription(response)
    assert text.count("[illegibile]") == 1
    assert "—" not in text and "，" not in text
    assert text.startswith("testo leggibile")


def test_transcription_strips_circled_numbers_and_indic_scripts():
    """Circled digits (①②④) and indic scripts (devanagari, tamil, bengali)
    are further vision-model artifact classes found live on the corpus."""
    response = {"choices": [{"message": {"content": "presentò il ② Otto fattori ①e dii della vall करता त तன ம"}}]}
    text = ocr._transcription(response)
    for alien in ("②", "①", "क", "ன", "ம"):
        assert alien not in text
    assert "presentò il [illegibile] Otto fattori" in text


def test_transcription_marks_underscore_confabulation_runs():
    """Runs of underscore-bearing tokens («pulle_ Je jix_ iix_ iix_») are the
    model's confabulation on unreadable print — the honest form is [illegibile].
    A lone embedded underscore (a time like «16_30») marks one unreadable char;
    long table-rule underscores become a space."""
    response = {"choices": [{"message": {"content": "risultato pulle_ jix_ iix_ iix_ fine colonna\n_________________\nMilano - 16_30"}}]}
    text = ocr._transcription(response)
    assert "pulle" not in text and "jix" not in text and "iix" not in text
    assert text.count("[illegibile]") >= 2  # the run + the 16_30 char
    assert "_________________" not in text
    assert "Milano - 16[illegibile]30" in text


def test_transcription_collapses_garbage_lines():
    """A line with several illegibile markers and almost no real text is a
    confabulated area; one marker for the whole line. Real content lines
    with a single marker (a time like «Milano - 16[illegibile]30») survive."""
    response = {"choices": [{"message": {"content": "titolo reale del giornale\n||pulle_ Je jix_ iix_ iix_ |\nMilano - 16_30"}}]}
    text = ocr._transcription(response)
    assert "pulle" not in text and "Je" not in text
    assert "titolo reale del giornale" in text
    assert "Milano - 16[illegibile]30" in text
    assert text.count("[illegibile]") >= 2


def test_pre_scale_single_request(tmp_path):
    """--pre-scale: an oversized page resizes to the band budget -> ONE tile."""
    from PIL import Image

    big = tmp_path / "1.jpg"
    Image.new("RGB", (4400, 3200), color=(100, 100, 100)).save(big, "JPEG")
    tiles = ocr._tiles(big, pre_scale=True)
    assert len(tiles) == 1
    # without pre-scale the same page needs 7 bands
    assert len(ocr._tiles(big)) == 7


def test_tiles_fine_grid_doubles_resolution(tmp_path):
    """Fine grid: 2 columns × N rows, every tile under the ~0.9MP budget,
    full page covered, row-major order (left column before right)."""
    from PIL import Image
    page = tmp_path / "page.jpg"
    Image.new("RGB", (2731, 3374), "white").save(page, format="JPEG")
    tiles = ocr._tiles(page, fine=True)
    assert len(tiles) >= 4
    decoded = [Image.open(io.BytesIO(t)) for t in tiles]
    try:
        assert all(img.size[0] <= 2731 // 2 + 80 for img in decoded)  # column width
        assert all(img.size[0] * img.size[1] < 950_000 for img in decoded)  # resolution budget
        # row-major: the first two tiles are the first row (left then right)
        assert decoded[0].size[1] == decoded[1].size[1]
    finally:
        for img in decoded:
            img.close()
