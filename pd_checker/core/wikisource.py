"""Emit the it.wikisource Index-page wikitext for each package item.

The Index namespace on it.wikisource is ns 110 ("Indice:...") and its
data table is transcluded from MediaWiki:Proofreadpage_index_template
(live grammar verified 2026-12-01). This module writes one local
.wiki file per item under pd_data/wikisource/; the owner can paste
them by hand or post them with the wikipost subcommand (create-only,
live gated by the owner's explicit go-ahead).
"""

from __future__ import annotations

import json
from pathlib import Path

from .newspdf import safe_name


def build_index_wikitext(item: dict, ctx: dict) -> str:
    """Build the Indice: page wikitext for one item.

    Field conventions verified live on it.wikisource ns 108/110 (Il buon cuore / Calani indexes, 2026-12-01).

    Args:
        item: one facts item (content_title, reference_year, images...).
        ctx: package context (provenance, upload_prefix...).

    Returns:
        The full Index-page wikitext, ready to paste.
    """
    title = item.get("content_title") or item["set_id"]
    year = item.get("reference_year")
    lang = (item.get("visible_text_lang") or "it").lower()
    lang_name = {"it": "italiano", "la": "latino", "fr": "francese"}.get(lang, "italiano")
    pages = item.get("images", [])
    n_pages = len(pages)

    # The Commons PDF this Index will point to (same name the pdf
    # subcommand builds; owner directive 2026-12-02: the name is the
    # bare content title — no upload_prefix glued).
    pdf_base = f"{safe_name(title)}.pdf"
    image = pdf_base

    author = item.get("author") or ""
    editor = item.get("publisher") or ""
    city = item.get("publication_city") or ctx.get("publication_city") or ""

    # NomePagina = Commons file base without .pdf extension (live: Indice:X.pdf → NomePagina=X)
    nome_pagina = image.rsplit(".pdf", 1)[0] if image.endswith(".pdf") else image
    lines = [
        "{{:MediaWiki:Proofreadpage_index_template",
        f"|Autore={author}",
        f"|NomePagina={nome_pagina}",
        f"|Titolo={title}",
        "|TitoloOriginale=",
        "|Sottotitolo=",
        "|LinguaOriginale=",
        f"|Lingua={lang_name}",
        "|Traduttore=",
        "|Illustratore=",
        "|Curatore=",
        f"|Editore={editor}",
        f"|Città={city}",
        f"|Anno={year if year is not None else ''}",
        f"|Fonte={ctx.get('provenance', '').strip() or '{{Scansione utente}}'}",
        # Immagine = numeric cover page number (live samples: Immagine=1, Immagine=5)
        "|Immagine=1",
        "|Progetto=",
        "|Argomento=",
        "|Qualità=",
        "|Pagine=<pagelist />",
        f"|Sommario=Indice dell'opera; pagine compilate dal PDF ({n_pages} scansioni).",
        "|Volumi=",
        "}}",
        "",
        "<noinclude>[[Categoria:Indici da verificare]]</noinclude>",
        "",
    ]
    return "\n".join(lines)


def build_page_wikitext(item: dict, ctx: dict, page_num: int) -> str:
    """Build one Pagina:<pdf>/<n> wikitext with the transcription prefilled.

    The per-page text comes from the item's ocr_texts keyed by image
    (the per-side transcription contract); the generic visible_text is
    the fallback. pagequality stays at level 1: the transcription is
    machine-fed and awaits human proofreading.
    """
    title = item.get("content_title") or item["set_id"]
    images = item.get("images", [])
    ocr = item.get("ocr_texts") or {}
    text = ""
    if images and page_num <= len(images):
        img = images[page_num - 1]
        text = ocr.get(img) or ocr.get(img.split("/")[-1]) or ""
    if not text:
        text = item.get("visible_text") or ""
    if not text:
        text = "(trascrizione della pagina non ancora disponibile)"
    # RigaIntestazione: page number left, title center, right empty (live: {{RigaIntestazione|2|IL BUON CUORE|}})
    # In an f-string's literal portion {{ renders as ONE brace: emit four
    # to keep the template call double-braced in the wikitext.
    header = (
        f"<noinclude><pagequality level=\"1\" />{{{{RigaIntestazione|{page_num}|{title}|}}}}</noinclude>"
    )
    return f"{header}\n{text}\n"


def build_indexes(folder: str, only_ready: bool = True) -> int:
    """Write one Index wikitext file per item under pd_data/wikisource/."""
    root = Path(folder)
    facts = json.loads((root / "pd_data" / "facts.json").read_text(encoding="utf-8"))
    ctx_path = root / "pd_data" / "context.json"
    ctx: dict = {}
    if ctx_path.exists():
        ctx = json.loads(ctx_path.read_text(encoding="utf-8"))

    pubdom_path = root / "pubdom.json"
    flags: dict[str, str] = {}
    if pubdom_path.exists():
        pub = json.loads(pubdom_path.read_text(encoding="utf-8"))
        flags = {i["file"]: i.get("upload", {}).get("flag") for i in pub.get("items", [])}

    out_dir = root / "pd_data" / "wikisource"
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = (ctx.get("upload_prefix") or "").strip()

    written = 0
    for item in facts:
        if only_ready and flags.get(item["file"]) != "ready":
            continue
        title = item.get("content_title") or item["set_id"]
        dest = out_dir / f"{safe_name(title)}.wiki"
        dest.write_text(build_index_wikitext(item, ctx), encoding="utf-8")
        written += 1
        print(f"[wikisource] {dest}", flush=True)
        # Pagina: skeletons — one per scan, transcription prefilled.
        pages_dir = out_dir / "pages" / safe_name(title)
        pages_dir.mkdir(parents=True, exist_ok=True)
        for n in range(1, len(item.get("images", [])) + 1):
            page_dest = pages_dir / f"pagina_{n}.wiki"
            page_dest.write_text(build_page_wikitext(item, ctx, n), encoding="utf-8")
        commons_pdf = f"{prefix} {safe_name(title)}.pdf".strip() if ctx.get("upload_prefix") else f"{safe_name(title)}.pdf"
        print(f"[wikisource] pagine: Pagina:{commons_pdf}/1..{len(item.get('images', []))} -> {pages_dir}", flush=True)
    return written


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Emit it.wikisource Index wikitext per item (local files, no posting)"
    )
    parser.add_argument("folder", help="Package folder (e.g. Giornali)")
    parser.add_argument("--all", action="store_true", help="Include items not flagged ready")
    args = parser.parse_args(argv)
    written = build_indexes(args.folder, only_ready=not args.all)
    print(f"[wikisource] {written} pagine Indice generate", flush=True)
    return 0
