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

"""OCR transcription of material folder images via a chat-completions OCR model.

The endpoint is OpenAI-compatible and configured via environment only
(credentials are never argv and never printed):

- PD_OCR_API_KEY              required (falls back to REGOLOAI_OPENCODE_API_KEY)
- PD_OCR_BASE_URL             default "https://api.regolo.ai/v1"
- PD_OCR_MODEL                default "deepseek-ocr-2"

``ocr <folder> [--file NAME]... [--apply]`` transcribes every image claimed in
facts.json (or only the named, claimed ones). With ``--apply`` each side's
transcription is written into the owning item's ``ocr_texts`` map in
facts.json, keyed by image basename; re-runs overwrite per file (idempotent).

Transcriptions are review evidence: the deterministic engine never treats them
as legal facts. A year that only OCR surfaces is promoted by the human via
reference_year / date_evidence (see SKILL.md).
"""

import argparse
import base64
import io
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE_URL = "https://api.regolo.ai/v1"
DEFAULT_MODEL = "mistral-small-4-119b"
_MAX_ATTEMPTS = 3
_TILE_MAX_PIXELS = 2_200_000  # per-band budget the vision model reads reliably
_TILE_OVERLAP = 48  # px; a line cut at a boundary is complete in the next band

_PROMPT = (
    "Trascrivi INTEGRALMENTE tutto il testo visibile in questo documento. "
    "NON riassumere, NON selezionare, NON parafrasare: ogni riga di testo leggibile "
    "deve apparire nell'output, nell'ordine di lettura dall'alto al basso e da sinistra a destra, "
    "colonna per colonna, nella lingua originale. "
    "NON INVENTARE MAI: se una zona e' illeggibile o poco leggibile scrivi [illegibile] — "
    "mai testo che non è stampato sul documento. "
    "Il documento e' un giornale d'epoca (primi decenni del Novecento): non introdurre "
    "nomi di aziende, tecnologie o concetti moderni. "
    "L'output DEVE essere completo: una pagina di giornale piena richiede migliaia di parole — "
    "non abbreviare mai. "
    "Non usare markdown, non tradurre, non commentare: restituisci solo la trascrizione piatta."
)


def api_key_from_env() -> str | None:
    return os.environ.get("PD_OCR_API_KEY") or os.environ.get("REGOLOAI_OPENCODE_API_KEY")


def _post(payload: dict, api_key: str, base_url: str, timeout: int) -> dict:
    """One POST to {base_url}/chat/completions, retrying 429s honoring Retry-After."""
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt < _MAX_ATTEMPTS:
                retry_after = (error.headers or {}).get("Retry-After", "")
                wait = int(retry_after) if retry_after.lstrip("+").isdigit() else 10 * attempt
                time.sleep(min(wait, 60))
                continue
            detail = error.read().decode("utf-8", "replace")[:400]
            raise RuntimeError(f"HTTP {error.code} da {url}: {detail}") from None
        except urllib.error.URLError as error:
            raise RuntimeError(f"errore di rete verso {url}: {error.reason}") from None
    raise RuntimeError(f"richiesta OCR fallita dopo {_MAX_ATTEMPTS} tentativi")


def _tiles(image_path: Path, fine: bool = False, pre_scale: bool = False) -> list[bytes]:
    """JPEG tiles the vision model reads reliably, top to bottom.

    Small scans stay whole (one tile). Tall pages split into full-width
    bands with a small vertical overlap: a text line cut at one boundary
    is complete in the neighbouring band (the duplicated overlap lines
    stay for the human proofread — pagequality level=1).

    pre_scale=True resizes an oversized page down to the band budget
    FIRST, so the whole page travels in ONE request: transcription does
    not need archival resolution, and large-print booklets read reliably
    at ~2.2MP — 7-band archival scans become 1 request each. Dense
    pages (newspapers) should keep the default banding or --fine-grid.

    fine=True: a 2-column grid instead — each tile ~0.9MP, roughly double
    the per-character resolution of full-width bands (live-verified
    2026-12-02: the masthead line the bands misread as «BERRARA» reads
    «Palazzo Sciarra» on a dedicated crop). Tiles go row-major: left
    column then right, row by row, so concatenation keeps reading order.
    """
    try:
        from PIL import Image
    except ImportError:
        raise SystemExit("[ocr] Pillow richiesto per il tiling delle pagine grandi: pip install Pillow")
    img = Image.open(image_path).convert("RGB")
    w, h = img.size
    if pre_scale and w * h > _TILE_MAX_PIXELS:
        scale = math.sqrt(_TILE_MAX_PIXELS / (w * h))
        img = img.resize((round(w * scale), round(h * scale)), Image.LANCZOS)
        w, h = img.size
    buf = io.BytesIO()
    if w * h <= _TILE_MAX_PIXELS:
        img.save(buf, format="JPEG", quality=92)
        return [buf.getvalue()]
    if not fine:
        n = max(2, math.ceil(w * h / _TILE_MAX_PIXELS))
        band_h = math.ceil(h / n)
        tiles: list[bytes] = []
        for i in range(n):
            top = i * band_h - _TILE_OVERLAP if i else 0
            bottom = min(h, (i + 1) * band_h + _TILE_OVERLAP)
            tile_buf = io.BytesIO()
            img.crop((0, top, w, bottom)).save(tile_buf, format="JPEG", quality=92)
            tiles.append(tile_buf.getvalue())
        return tiles
    # Fine grid: 2 columns × N rows, 40px overlap on both axes, row-major.
    target = 900_000  # per-tile pixel budget (the live-verified sweet spot)
    rows = max(2, math.ceil((w / 2) * h / target))
    row_h = math.ceil(h / rows)
    tiles = []
    for r in range(rows):
        top = r * row_h - _TILE_OVERLAP if r else 0
        bottom = min(h, (r + 1) * row_h + _TILE_OVERLAP)
        for c in range(2):
            left = c * math.ceil(w / 2) - 40 if c else 0
            right = min(w, (c + 1) * math.ceil(w / 2) + (40 if c == 0 else 0))
            tile_buf = io.BytesIO()
            img.crop((left, top, right, bottom)).save(tile_buf, format="JPEG", quality=92)
            tiles.append(tile_buf.getvalue())
    return tiles


def _payload(image_bytes: bytes, model: str) -> dict:
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return {
        "model": model,
        "max_tokens": 6000,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}},
                    {"type": "text", "text": _PROMPT},
                ],
            }
        ],
    }


# Invisible/format characters the vision model emits as artifacts: zero-width
# spaces, soft hyphens, bidi marks, variation selectors. Dropped; thin
# spaces normalize to real spaces.
_INVISIBLE = re.compile("[\u00ad\u200b\u200e\u200f\u2028\u2029\ufeff\ufe00-\ufe0f]")
_THIN_SPACE = re.compile("[\u2009\u202f\u205f]")

# Script and symbol blocks that never appear in this archive's material
# (Italian period newspapers): every writing system beyond Latin — greek,
# cyrillic, hebrew, arabic, ALL indic scripts (devanagari, bengali, tamil,
# telugu, kannada, malayalam…), thai, tibetan, myanmar, georgian, hangul,
# CJK, kana — plus circled numbers (①②), arrows, math, dingbats, emoji,
# fullwidth forms. Live-verified 2026-12-02: the model splices these into
# real text exactly where the print is unreadable.
_FOREIGN_SCRIPT = re.compile(
    "[\u0370-\u03ff\u0400-\u04ff\u0590-\u05ff\u0600-\u08ff"
    "\u0900-\u109f\u10a0-\u10ff\u1100-\u11ff\u1780-\u18af"
    "\u2190-\u21ff\u2200-\u22ff\u2300-\u23ff\u2400-\u245f\u2460-\u24ff"
    "\u2500-\u259f\u2600-\u27bf\u2b00-\u2bff"
    "\u3001-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff"
    "\uff00-\uffef\U0001F000-\U0001FAFF]+"
)


def _transcription(response: dict) -> str:
    choices = response.get("choices") or []
    if not choices:
        raise RuntimeError("risposta OCR senza 'choices'")
    content = (choices[0].get("message") or {}).get("content")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("risposta OCR senza testo")
    # Foreign-script runs are vision-model artifacts on degraded print: mark
    # the unreadable spot honestly instead of keeping alien glyphs. The
    # ideographic space (\u3000) is whitespace, normalize it to a real space
    # before the strip so it never becomes an illegibile marker.
    content = content.replace("\u3000", " ")
    content = _THIN_SPACE.sub(" ", content)
    content = _INVISIBLE.sub("", content)
    content = _FOREIGN_SCRIPT.sub("[illegibile]", content)
    # Underscore artifacts: runs of underscore-bearing tokens («pulle_ Je jix_
    # iix_ iix_») are the model's confabulation on unreadable areas; long
    # underscore runs (_______________) are its rendering of table rules;
    # a lone embedded underscore («16_30») is one unreadable character.
    content = re.sub(r"(?:\S*_\S*[ \t]*){2,}", "[illegibile] ", content)
    content = re.sub(r"_{2,}", " ", content)
    content = content.replace("_", "[illegibile]")
    # A line carrying several illegibile markers and almost no real text
    # («pulle[illegibile] Je [illegibile]») is the model's confabulation on an
    # unreadable area: the honest form is one marker for the whole line.
    # Real content lines (e.g. «Milano - 16[illegibile]30") carry one marker
    # at most and stay untouched.
    cleaned_lines = []
    for line in content.split("\n"):
        if line.count("[illegibile]") >= 2:
            real = len(re.sub(r"[^\wà-ÿ]", "", line.replace("[illegibile]", "")))
            if real <= 7:
                cleaned_lines.append("[illegibile]")
                continue
        cleaned_lines.append(line)
    content = "\n".join(cleaned_lines)
    # Normalize marker variants and collapse runs: the model emits
    # [illegibile]—[illegibile]，[illegibile] chains on fully unreadable
    # areas — one marker is the honest, Wikisource-friendly form.
    content = re.sub(r"\[illeg[a-z]*\]", "[illegibile]", content, flags=re.IGNORECASE)
    content = re.sub(r"(?:\[illegibile\][\s\u2014\u2013-]*){2,}", "[illegibile] ", content)
    # markdown artifacts the vision model emits despite the prompt (bold
    # markers, heading hashes) — they must not reach Wikisource wikitext.
    # Mid-line # runs (e.g. «31##ore##2005») are the model's fragment
    # separators: hashes never appear in period newspaper typography.
    content = content.replace("**", "")
    # code fences: the model sometimes wraps whole pages in ``` blocks —
    # fences never appear in period newspaper typography
    content = re.sub(r"^```[a-z]*\s*$", "", content, flags=re.MULTILINE)
    content = re.sub(r"^#{1,6}\s*", "", content, flags=re.MULTILINE)
    content = content.replace("#", " ")
    return content.strip()


def _claims(folder: Path) -> tuple[list, Path]:
    facts_path = next(
        (p for p in (folder / "facts.json", folder / "pd_data" / "facts.json") if p.exists()),
        None,
    )
    if facts_path is None:
        raise SystemExit(f"[ocr] manca facts.json in {folder} o {folder / 'pd_data'}")
    items = json.loads(facts_path.read_text(encoding="utf-8"))
    return items, facts_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="OCR transcription of the folder's scans (default mistral-small-4-119b via regolo, env-configured)."
    )
    parser.add_argument("folder", help="Material folder (needs facts.json)")
    parser.add_argument(
        "--file",
        dest="files",
        action="append",
        metavar="NAME",
        help="Transcribe only this image basename (repeatable; must be claimed by an item)",
    )
    parser.add_argument("--apply", action="store_true", help="Write the transcriptions into facts.json (ocr_texts per item)")
    parser.add_argument("--fine-grid", action="store_true", help="2-column tile grid (~0.9MP per tile): double per-character resolution for degraded pages")
    parser.add_argument("--pre-scale", action="store_true", help="Resize oversized pages to the band budget first: one request per page instead of 5-7 bands — safe for large-print booklets, not for dense newspaper pages")
    parser.add_argument("--timeout", type=int, default=600, help="Per-request timeout in seconds (default 600)")
    args = parser.parse_args(argv)

    api_key = api_key_from_env()
    if not api_key:
        print("[ocr] manca la chiave API: imposta PD_OCR_API_KEY (o REGOLOAI_OPENCODE_API_KEY)", file=sys.stderr)
        return 2
    base_url = os.environ.get("PD_OCR_BASE_URL", DEFAULT_BASE_URL)
    model = os.environ.get("PD_OCR_MODEL", DEFAULT_MODEL)

    folder = Path(args.folder)
    items, facts_path = _claims(folder)

    # Claimed images keyed by the full folder-prefixed path (the facts.json
    # contract, e.g. "Giornali/La-Fiamma/1.jpg"); a basename key maps to the
    # last item claiming it (legacy flat folders).
    claimed: dict[str, int] = {}
    by_basename: dict[str, str] = {}
    for index, item in enumerate(items):
        for img in item.get("images", []):
            claimed[img] = index
            by_basename[img.split("/")[-1]] = img
    if not claimed:
        print("[ocr] nessuna immagine reclamata in facts.json", file=sys.stderr)
        return 1

    if args.files:
        resolved: list[str] = []
        unknown: list[str] = []
        for name in args.files:
            if name in claimed:
                resolved.append(name)
            elif name in by_basename:
                resolved.append(by_basename[name])
            else:
                unknown.append(name)
        if unknown:
            print(f"[ocr] file non reclamati dal pacchetto: {', '.join(unknown)}", file=sys.stderr)
            return 1
        ordered = list(dict.fromkeys(resolved))
    else:
        ordered = sorted(claimed)

    print(f"== OCR {folder.name}: {len(ordered)} immagine/i (modello {model}) ==")
    collected: dict[str, str] = {}
    failures: list[str] = []
    for name in ordered:
        image_path = Path(name) if Path(name).exists() else folder / name.split("/")[-1]
        if not image_path.exists():
            print(f"[ERRORE] {name}: file assente")
            failures.append(name)
            continue
        print(f"[OCR] {name} …", flush=True)
        try:
            parts: list[str] = []
            tiles = _tiles(image_path, fine=args.fine_grid, pre_scale=args.pre_scale)
            for j, tile in enumerate(tiles, 1):
                if len(tiles) > 1:
                    print(f"  [banda {j}/{len(tiles)}] …", flush=True)
                response = _post(_payload(tile, model), api_key, base_url, args.timeout)
                parts.append(_transcription(response))
            text = "\n\n".join(parts)
        except RuntimeError as error:
            print(f"[ERRORE] {name}: {error}")
            failures.append(name)
            continue
        collected[name] = text
        print(f"[OK] {name}: {len(text)} caratteri")

    if args.apply and collected:
        by_item: dict[int, dict[str, str]] = {}
        for name, text in collected.items():
            by_item.setdefault(claimed[name], {})[name] = text
        for index, per_file in by_item.items():
            merged = dict(items[index].get("ocr_texts") or {})
            merged.update(per_file)
            items[index]["ocr_texts"] = merged
        facts_path.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[apply] ocr_texts scritto in {facts_path} ({len(collected)} lato/i)")
    elif collected:
        print("\n".join(f"--- {name} ---\n{text}" for name, text in collected.items()))

    if failures:
        print(f"[ocr] {len(failures)} trascrizione/i fallite: {', '.join(failures)}", file=sys.stderr)
        return 1
    return 0
