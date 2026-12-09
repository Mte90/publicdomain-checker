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

"""Post the Wikisource pages to it.wikisource via the MediaWiki API.

The last automation step of the newspaper flow (owner directive
2026-12-01: ONE command that publishes to Commons AND Wikisource).
For every ready item whose PDF is already on Commons, this module
creates — never overwrites — the Indice: page and the Pagina:/n
pages carrying the prefilled transcription.

Credentials (env):
    PD_WS_OAUTH_TOKEN  OAuth 2 owner-only bearer token for it.wikisource
                       (falls back to PD_WM_OAUTH_TOKEN — owner directive
                       2026-12-02: one Wikimedia token for both targets,
                       provided the consumer grants include page creation)
    PD_WS_CONTACT     contact User-Agent string (falls back to PD_WM_CONTACT)

Dry-run by default; --live performs the edits. Items whose PDF is not
on Commons yet are skipped with a reason: their Index would render a
browsable-but-empty image area on Wikisource.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

from .wikisource import build_index_wikitext, build_page_wikitext
from .newspdf import safe_name

WS_API = "https://it.wikisource.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"


def load_credentials() -> dict[str, str | None]:
    # Owner directive 2026-12-02: use the same token for Commons and
    # it.wikisource — the Wikimedia owner-only token is account-global.
    # PD_WS_OAUTH_TOKEN stays as an explicit per-target override.
    return {
        "oauth_token": os.environ.get("PD_WS_OAUTH_TOKEN") or os.environ.get("PD_WM_OAUTH_TOKEN"),
        "contact": os.environ.get("PD_WS_CONTACT") or os.environ.get("PD_WM_CONTACT"),
    }


def _missing_credentials_message() -> str:
    return (
        "Credenziali it.wikisource mancanti: imposta\n"
        "  PD_WS_OAUTH_TOKEN=<token> (OAuth 2 owner-only)\n"
        "  oppure riusa PD_WM_OAUTH_TOKEN: il token Wikimedia e' unico per\n"
        "  l'account e vale anche su it.wikisource se il consumer ha i\n"
        "  grants di creazione/modifica pagine\n"
        "  PD_WS_CONTACT=<utente> <email-di-contatto> (fallback: PD_WM_CONTACT)\n"
        "Il consumer si registra su meta.wikimedia.org in\n"
        "Speciale:OAuthConsumerRegistration (owner-only, token immediato).\n"
        "Senza token si resta in dry-run."
    )


def create_opener(cookiejar: CookieJar | None = None) -> urllib.request.OpenerDirector:
    if cookiejar is None:
        cookiejar = CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookiejar))


def _api(opener, credentials: dict, params: dict, base_url: str = WS_API, raw: bytes | None = None):
    headers = {
        "User-Agent": credentials.get("contact") or "pd-checker",
    }
    if credentials.get("oauth_token"):
        headers["Authorization"] = f"Bearer {credentials['oauth_token']}"
    if raw is None:
        raw = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(base_url, data=raw, method="POST", headers=headers)
    with opener.open(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_csrf_token(opener, credentials: dict) -> str | None:
    data = _api(opener, credentials, {"action": "query", "meta": "tokens", "type": "csrf", "format": "json"})
    token = data.get("query", {}).get("tokens", {}).get("csrftoken")
    if not token or token == "+\\":
        print("[wikipost] ERROR: CSRF token non ottenuto", file=sys.stderr)
        return None
    return token


def page_exists(opener, credentials: dict, site: str, titles: list[str]) -> set[str]:
    """Return the subset of titles that already exist (read, any wiki)."""
    if not titles:
        return set()
    exists = set()
    for i in range(0, len(titles), 50):
        batch = titles[i:i + 50]
        base = WS_API if site == "it.wikisource" else COMMONS_API
        data = _api(opener, credentials, {
            "action": "query", "titles": "|".join("File:" + t if site == "commons" and not t.startswith("File:") else t
                                                  for t in batch),
            "format": "json"}, base_url=base)
        for page in data.get("query", {}).get("pages", {}).values():
            if "missing" not in page:
                exists.add(page.get("title", ""))
    return exists


def _normalize_title(full: str, suffix: str) -> str:
    return f"{full.strip()}{suffix}"


def post_pages(folder: str, live: bool = False) -> int:
    """Create the Indice: and Pagina: pages for ready items with a PDF on Commons.

    Returns the number of pages created (live) or planned (dry-run).
    """
    root = Path(folder)
    facts = json.loads((root / "pd_data" / "facts.json").read_text(encoding="utf-8"))
    ctx_path = root / "pd_data" / "context.json"
    ctx: dict = {}
    if ctx_path.exists():
        ctx = json.loads(ctx_path.read_text(encoding="utf-8"))
    flags = {}
    pubdom_path = root / "pubdom.json"
    if pubdom_path.exists():
        pub = json.loads(pubdom_path.read_text(encoding="utf-8"))
        flags = {i["file"]: i.get("upload", {}).get("flag") for i in pub.get("items", [])}

    credentials = load_credentials()

    planned: list[tuple[str, str]] = []  # (title, wikitext)
    skipped: list[tuple[str, str]] = []  # (title, reason)
    opens_opener = None
    existing_commons: set[str] = set()

    candidates = [f for f in facts if flags.get(f["file"]) == "ready"]
    if live and not credentials.get("oauth_token"):
        print(_missing_credentials_message(), file=sys.stderr)
        return 1

    if candidates:
        opens_opener = create_opener()
        for item in candidates:
            title = item.get("content_title") or item["set_id"]
            safe = safe_name(title)
            # Direttiva 2026-12-02: i titoli Indice:/Pagina: rispecchiano
            # il nome Commons del PDF = solo il titolo, senza prefissi.
            pdf_name = f"{safe}.pdf"
            commons_titles = [f"File:{pdf_name}"]
            on_commons = page_exists(opens_opener, credentials, "commons", commons_titles) if live else set()
            if live and f"File:{pdf_name}" not in on_commons:
                skipped.append((f"Indice:{pdf_name}", "PDF non ancora su Commons (esegui push --pdf prima)"))
                continue
            planned.append((f"Indice:{pdf_name}", build_index_wikitext(item, ctx)))
            for n in range(1, len(item.get("images", [])) + 1):
                planned.append((f"Pagina:{pdf_name}/{n}", build_page_wikitext(item, ctx, n)))

    if not live:
        for title, _ in planned:
            print(f"[DRY-RUN] creerebbe {title}")
        for title, reason in skipped:
            print(f"[SKIP] {title}: {reason}")
        print(f"[wikipost] dry-run: {len(planned)} pagine pianificate, {len(skipped)} saltate")
        return 0

    csrf_token = get_csrf_token(opens_opener, credentials)
    if not csrf_token:
        return 1
    print("[wikipost] CSRF token obtained", file=sys.stderr)

    existing_ws = page_exists(opens_opener, credentials, "it.wikisource", [t for t, _ in planned])
    created = 0
    for title, text in planned:
        canonical = title
        if canonical in existing_ws:
            print(f"[SKIP] {canonical}: gia' esistente su it.wikisource — non toccata")
            continue
        # The existence check is batched and normalized to the canonical
        # display title; a mismatch still guards against overwriting via
        # the edit API createonly flag below.
        data = _api(opens_opener, credentials, {
            "action": "edit", "format": "json",
            "title": canonical, "text": text,
            "summary": "Indice e trascrizione generati da pd-checker (archivio familiare)",
            "token": csrf_token,
            "createonly": "1",
        })
        if data.get("edit", {}).get("result") == "Success":
            print(f"[OK] {canonical}")
            created += 1
        else:
            err = data.get("error", data.get("edit", {}))
            print(f"[FAILED] {canonical}: {err}")
        time.sleep(0.5)

    for title, reason in skipped:
        print(f"[SKIP] {title}: {reason}")
    print(f"[wikipost] {created} pagine create, {len(skipped)} saltate")
    return 0


def build_manual_page(folder: str) -> Path | None:
    """Generate the browser-assisted publish page for the captcha-blocked flow.

    The WMF hCaptcha policy (2026-12-01, T430520) demands a captcha token for
    API edits from sessions without skipcaptcha — a CLI cannot produce one.
    This page carries one auto-submitting form per planned page: the browser
    POSTs the wikitext to the it.wikisource edit form, which re-renders
    PREFILLED (token dance), and the human clicks «Pubblica» — the browser
    session passes the invisible hCaptcha natively.
    """
    import html as _html

    root = Path(folder)
    facts = json.loads((root / "pd_data" / "facts.json").read_text(encoding="utf-8"))
    ctx_path = root / "pd_data" / "context.json"
    ctx: dict = {}
    if ctx_path.exists():
        ctx = json.loads(ctx_path.read_text(encoding="utf-8"))
    flags = {}
    pubdom_path = root / "pubdom.json"
    if pubdom_path.exists():
        pub = json.loads(pubdom_path.read_text(encoding="utf-8"))
        flags = {i["file"]: i.get("upload", {}).get("flag") for i in pub.get("items", [])}

    candidates = [f for f in facts if flags.get(f["file"]) == "ready"]
    planned: list[tuple[str, str]] = []
    for item in candidates:
        title = item.get("content_title") or item["set_id"]
        safe = safe_name(title)
        pdf_name = f"{safe}.pdf"
        planned.append((f"Indice:{pdf_name}", build_index_wikitext(item, ctx)))
        for n in range(1, len(item.get("images", [])) + 1):
            planned.append((f"Pagina:{pdf_name}/{n}", build_page_wikitext(item, ctx, n)))
    if not planned:
        print("[wikipost] niente da pubblicare")
        return None

    credentials = load_credentials()
    opener = create_opener()
    existing = page_exists(opener, credentials, "it.wikisource", [t for t, _ in planned])

    summary = "Indice e trascrizione generati da pd-checker (archivio familiare)"
    blocks: list[str] = []
    for title, text in planned:
        if title in existing:
            blocks.append(
                f'<div class="page done"><span class="title">{_html.escape(title)}</span>'
                '<span class="state">già su Wikisource ✓</span></div>')
            continue
        esc_text = _html.escape(text)
        esc_title = _html.escape(title)
        blocks.append(
            f'<div class="page"><span class="title">{_html.escape(title)}</span>'
            f'<button class="copy" data-text="{esc_text}">1. Copia il testo</button>'
            f'<a class="open" target="_blank" href="https://it.wikisource.org/w/index.php?title={urllib.parse.quote(title)}&amp;action=edit&amp;redlink=1">2. Apri su Wikisource</a>'
            '</div>')
    pending = sum(1 for t, _ in planned if t not in existing)
    page = (
        "<!DOCTYPE html><html lang=\"it\"><head><meta charset=\"utf-8\">"
        "<title>pubblicazione manuale assistita — it.wikisource</title>"
        "<style>"
        "body{font-family:system-ui;max-width:900px;margin:2rem auto;padding:0 1rem}"
        ".page{display:flex;gap:.5rem;align-items:center;padding:.4rem 0;border-bottom:1px solid #eee}"
        ".title{flex:1;font-size:.85rem}"
        ".done .title{color:#0a7}.done .state{color:#0a7;font-weight:bold}"
        "button{padding:.35rem .8rem;cursor:pointer}"
        ".copy{background:#ffd;font-weight:bold}"
        "a.open{padding:.35rem .8rem;background:#04a;color:#fff;text-decoration:none;border-radius:4px;font-weight:bold}"
        "h1{font-size:1.2rem}ol{font-size:.95rem}ol li{margin:.3rem 0}"
        ".hint{background:#eef;padding:.6rem;border-left:4px solid #04a;margin:.5rem 0}"
        "</style></head><body>"
        "<h1>Pubblicazione assistita — it.wikisource</h1>"
        "<ol>"
        "<li>Per ogni pagina in lista premi <strong>1. Copia il testo</strong> (il testo finisce negli appunti)."
        "Se il tasto non funziona, premi e tieni premuto sulla riga, oppure usa il tasto destro → Copia.</li>"
        "<li>Premi <strong>2. Apri su Wikisource</strong>: si apre una scheda con la pagina di modifica.</li>"
        "<li>Nella scheda di Wikisource, <strong>clicca dentro il riquadro grande bianco</strong> "
        "(quello vuoto, sotto la riga «Oggetto/modifica senza sommario»), poi premi <strong>Ctrl+V</strong>: "
        "il testo che hai copiato appare nel riquadro.</li>"
        "<li>Scorri in fondo e clicca <strong>«Pubblica pagina»</strong>. L'hCaptcha in modalità invisibile "
        "passa da solo; se compare una sfida, completala.</li>"
        "<li>Torna qui e passa alla pagina successiva.</li>"
        "</ol>"
        "<div class=\"hint\">Serve essere <strong>connessi a it.wikisource</strong> nel browser. "
        "Le pagine già create sono verificate automaticamente e segnate ✓ alla prossima generazione "
        "(riesegui il comando per aggiornare la lista).</div>"
        f"<p><strong>{pending} pagine da pubblicare</strong> su {len(planned)} pianificate.</p>"
        + "".join(blocks) +
        "<script>document.querySelectorAll('button.copy').forEach(b=>b.onclick=()=>{"
        "navigator.clipboard.writeText(b.dataset.text).then(()=>{b.textContent='Copiato ✓';"
        "setTimeout(()=>b.textContent='1. Copia il testo',2000);});});</script>"
        "</body></html>")
    out = root / "pd_data" / "wikisource" / "manual_publish.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(f"[wikipost] {pending} pagine da pubblicare, {len(planned)-pending} già esistenti")
    print(f"[wikipost] apri nel browser: {out}")
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Post Indice:/Pagina: pages to it.wikisource (dry-run default; --live to post; --manual for the browser-assisted flow)"
    )
    parser.add_argument("folder", help="Package folder")
    parser.add_argument("--live", action="store_true", help="Post the pages via the API")
    parser.add_argument("--manual", action="store_true", help="Generate the browser-assisted publish page (for the hCaptcha policy that blocks pure-API edits)")
    args = parser.parse_args(argv)
    if args.manual:
        out = build_manual_page(args.folder)
        return 0 if out else 1
    return post_pages(args.folder, live=args.live)
