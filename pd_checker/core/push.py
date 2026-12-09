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

"""Wikimedia Commons upload module.

Provides the `push` subcommand for uploading ready items to Wikimedia Commons.

Usage:
    python3 -m pd_checker push <folder> [--live] [--filename-prefix PREFIX]

Security:
    - Credentials ONLY from environment variables (never argv, never files)
    - PD_WM_OAUTH_TOKEN: OAuth 2 bearer token
    - PD_WM_BOT_USER + PD_WM_BOT_PASSWORD: bot-password login flow
    - PD_WM_CONTACT: contact info for User-Agent (required by Wikimedia API)
    - Never log or print credentials
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from http.cookiejar import CookieJar
from typing import Any


# =============================================================================
# Credential handling (env vars ONLY)
# =============================================================================

def get_credentials() -> dict[str, str | None]:
    """Load credentials from environment variables only.
    
    Returns:
        Dict with keys: 'oauth_token', 'bot_user', 'bot_password', 'contact'
        Values are None if not set.
    """
    return {
        "oauth_token": os.environ.get("PD_WM_OAUTH_TOKEN"),
        "bot_user": os.environ.get("PD_WM_BOT_USER"),
        "bot_password": os.environ.get("PD_WM_BOT_PASSWORD"),
        "contact": os.environ.get("PD_WM_CONTACT", "<pd-checker> (no contact set)"),
    }


def validate_credentials(credentials: dict[str, str | None], live: bool) -> tuple[str | None, str]:
    """Validate credentials for live upload.
    
    Args:
        credentials: Dict from get_credentials()
        live: Whether this is a live upload
        
    Returns:
        Tuple of (auth_method, error_message)
        auth_method is 'oauth' or 'bot-password' or None
        error_message is empty string on success
    """
    if not live:
        return None, ""
    
    # Check for credentials
    has_oauth = credentials["oauth_token"] is not None
    has_bot = credentials["bot_user"] is not None and credentials["bot_password"] is not None
    
    if not has_oauth and not has_bot:
        return None, (
            "Nessuna credenziale trovata. Imposta una delle seguenti variabili d'ambiente:\n"
            "  PD_WM_OAUTH_TOKEN=<token> (OAuth 2 bearer token, preferibile)\n"
            "  oppure\n"
            "  PD_WM_BOT_USER=<username> e PD_WM_BOT_PASSWORD=<password>"
        )
    
    # Prefer OAuth
    if has_oauth:
        return "oauth", ""
    
    return "bot-password", ""


# =============================================================================
# Wikitext assembler
# =============================================================================

def build_wikitext(item: dict, other_versions: str | None = None, tracking_category: str | None = "Uploaded with pd-checker") -> str:
    """Build Commons description page wikitext from an item package.
    
    Args:
        item: Item dict with 'information', 'commons_templates', 'commons_categories'
        other_versions: value for the |other_versions= field (the data link to the
            retro side); omitted when the item has no retro side
        tracking_category: Category tag for tool uploads; None disables tracking.
            Default: "Uploaded with pd-checker"
    
    Returns:
        Wikitext string for the file description page
    """
    lines = []
    
    # {{Information}} template
    info = item.get("information", {})
    description = info.get("description", "")
    date = info.get("date", "")
    source = info.get("source", "{{Self-scanned}}")
    author = info.get("author", "")
    author_role = item.get("extracted_facts", {}).get("author_role", "")
    publisher = item.get("extracted_facts", {}).get("publisher", "")
    
    # Handle author: if it's a printing works or role is printer/publisher, use {{unknown|author}}
    author_from_info = info.get("author", "")
    if author_role in ("printer", "publisher") or any(
        marker in (author_from_info or "").lower()
        for marker in ["stab.", "tipografia", "arti grafiche", "stamperia", "editore"]
    ):
        # The imprint stays in the description (already in the transcription):
        # |source= carries only the archive attribution.
        author_display = "{{unknown|author}}"
    else:
        author_display = author_from_info if author_from_info else "{{unknown|author}}"
    
    # Build Information template
    lines.append("{{Information")
    lines.append(f" |description={description}")
    lines.append(f" |date={date if date else 'n/d'}")
    lines.append(f" |source={source}")
    lines.append(f" |author={author_display}")
    lines.append(" |permission=")
    if other_versions:
        lines.append(f" |other_versions={other_versions}")
    lines.append("}}")
    lines.append("")
    
    # License templates
    license_templates = item.get("commons_templates", [])
    for template in license_templates:
        lines.append(template)
    if license_templates:
        lines.append("")
    
    # Source template (always include)
    source_template = item.get("source_template", "{{Self-scanned}}")
    lines.append(source_template)
    lines.append("")
    
    # Caveat templates
    caveat_templates = item.get("caveat_templates", [])
    for template in caveat_templates:
        lines.append(template)
    if caveat_templates:
        lines.append("")
    
    # Categories
    categories = item.get("commons_categories", [])
    for cat in categories:
        lines.append(f"[[{cat}]]")
    
    # Tracking category (tool-seeded, appears after user categories)
    if tracking_category:
        lines.append(f"[[Category:{tracking_category}]]")
    
    return "\n".join(lines)


# =============================================================================
# Filename derivation
# =============================================================================

def derive_filename(item: dict, prefix: str, item_number: int, total_items: int = 1) -> str:
    """Derive the Commons filename for an item's front side.

    Content-themed naming takes priority: when extracted_facts.content_title is
    present, the file is named after what it IS — '<content_title> [<annata>]<ext>'.
    The title is authored by the extraction step and must be unique in the
    package: push's acceptance gate refuses items whose derived name collides
    with an earlier item's, instead of silently renumbering them.

    Without a content_title the legacy prefix scheme applies:
    '<prefix> [<annata>]<ext>' (single-item package) or
    '<prefix> [<annata>] - <item_number><ext>' (multi-item package).

    The annata (operative reference year) is omitted when the item carries no
    reference year — never an empty gap in the name.

    Args:
        item: Item dict (used for validation + reference year)
        prefix: Filename prefix from --filename-prefix (legacy/fallback scheme)
        item_number: Item number (1-based, legacy multi-item scheme)
        total_items: Total number of items in the package (legacy single/multi scheme)

    Returns:
        Filename string like "<content_title> <year>.png" (content-titled) or
        "<prefix> <year>.png" / "<prefix> <year> - <n>.png" (legacy scheme).
    """
    facts = item.get("extracted_facts") or {}

    # Get image extension from first image
    images = facts.get("images", [])
    ext = ".png"  # default
    if images:
        first_image = images[0]
        ext = Path(first_image).suffix.lower()
        if not ext:
            ext = ".png"

    # Annata (operative reference year) — owner convention: part of the Commons filename
    year = item.get("reference_year") or facts.get("reference_year")
    year_part = f" {year}" if isinstance(year, int) else ""

    title = (facts.get("content_title") or "").strip()
    if title:
        # Commons/MediaWiki titles reject a set of characters; the Italian
        # editorial colon style ("Titolo: dettaglio") becomes the archive's
        # dash style so the derived name is always a valid, linkable title.
        safe_title = re.sub(r"\s*:\s*", " - ", title)
        safe_title = re.sub(r'[#<>\[\]{}|/\\?*"]+', "-", safe_title)
        safe_title = re.sub(r"\s{2,}", " ", safe_title).strip()
        # A title that already carries the annata ("La Fiamma, 30 ottobre
        # 1921") must not repeat it — the year is appended only when the
        # name does not already contain it (owner report 2026-12-02).
        if isinstance(year, int) and not re.search(rf"(?<!\d){year}(?!\d)", safe_title):
            safe_title = f"{safe_title} {year}"
        return f"{safe_title}{ext}"

    # Legacy prefix-based scheme: only for items without a content_title
    if total_items == 1:
        return f"{prefix}{year_part}{ext}"
    return f"{prefix}{year_part} - {item_number}{ext}"



def _resolve_image_path(folder: Path, name: str) -> Path | None:
    """Resolve an image reference to an existing path.

    Image names arrive in different encodings depending on the pipeline
    version: absolute paths, folder-prefixed ('Cardinale-Del-Val/1_fronte.png')
    or bare filenames ('1_fronte.png'). All three must resolve.
    """
    p = Path(name)
    if p.is_absolute():
        return p if p.exists() else None
    if (folder / p).exists():
        return folder / p
    if (folder / p.name).exists():
        return folder / p.name
    if p.exists():
        return p
    return None


# =============================================================================
# Upload flow
# =============================================================================

def create_opener(cookiejar: CookieJar | None = None) -> urllib.request.OpenerDirector:
    """Create urllib opener with optional cookie jar.
    
    Args:
        cookiejar: CookieJar for session persistence, or None
        
    Returns:
        Configured OpenerDirector
    """
    opener = urllib.request.build_opener()
    if cookiejar:
        opener.add_handler(urllib.request.HTTPCookieProcessor(cookiejar))
    return opener


def login_bot_password(opener: urllib.request.OpenerDirector, credentials: dict[str, str | None]) -> tuple[bool, str]:
    """Login using bot-password flow.
    
    Args:
        opener: Opener with cookie jar
        credentials: Dict with 'bot_user', 'bot_password'
        
    Returns:
        Tuple of (success, message)
    """
    base_url = "https://commons.wikimedia.org/w/api.php"
    
    # Step 1: Get login token
    params = {
        "action": "query",
        "meta": "tokens",
        "type": "login",
        "format": "json",
    }
    url = f"{base_url}?{urllib.parse.urlencode(params)}"
    
    try:
        req = urllib.request.Request(url, headers={"User-Agent": credentials["contact"]})
        with opener.open(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, TimeoutError) as e:
        return False, f"Errore rete ottenendo login token: {e}"
    
    login_token = data.get("query", {}).get("tokens", {}).get("logintoken")
    if not login_token:
        return False, "Login token non ricevuto dall'API"
    
    # Step 2: Login
    params = {
        "action": "login",
        "lgname": credentials["bot_user"],
        "lgpassword": credentials["bot_password"],
        "lgtoken": login_token,
        "format": "json",
    }
    
    try:
        req = urllib.request.Request(
            base_url,
            data=urllib.parse.urlencode(params).encode("utf-8"),
            method="POST",
            headers={"User-Agent": credentials["contact"]}
        )
        with opener.open(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, TimeoutError) as e:
        return False, f"Errore durante il login: {e}"
    
    login_result = data.get("login", {}).get("result")
    if login_result != "Success":
        return False, f"Login fallito: {data.get('login', {})}"
    
    return True, "Login riuscito"


def get_csrf_token(opener: urllib.request.OpenerDirector, credentials: dict[str, str | None]) -> tuple[str | None, str]:
    """Get CSRF token for upload.
    
    Args:
        opener: Opener with cookie jar (must be logged in)
        credentials: Dict with 'contact'
        
    Returns:
        Tuple of (token, error_message)
    """
    base_url = "https://commons.wikimedia.org/w/api.php"
    
    params = {
        "action": "query",
        "meta": "tokens",
        "type": "csrf",
        "format": "json",
    }
    url = f"{base_url}?{urllib.parse.urlencode(params)}"
    
    try:
        req = urllib.request.Request(url, headers={"User-Agent": credentials["contact"]})
        with opener.open(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, TimeoutError) as e:
        return None, f"Errore rete ottenendo CSRF token: {e}"
    
    token = data.get("query", {}).get("tokens", {}).get("csrftoken")
    if not token:
        return None, "CSRF token non ricevuto dall'API"
    
    return token, ""


def upload_file(
    opener: urllib.request.OpenerDirector,
    filepath: Path,
    filename: str,
    wikitext: str,
    comment: str,
    token: str,
    credentials: dict[str, str | None]
) -> tuple[bool, dict]:
    """Upload a single file to Wikimedia Commons.
    
    Args:
        opener: Opener with cookie jar
        filepath: Path to image file
        filename: Commons filename
        wikitext: File description wikitext
        comment: Upload comment
        token: CSRF token
        credentials: Dict with 'contact'
        
    Returns:
        Tuple of (success, response_dict)
        On warning (exists/duplicate), success=False but response contains warning info
    """
    base_url = "https://commons.wikimedia.org/w/api.php"
    
    # Read file bytes
    try:
        with open(filepath, "rb") as f:
            file_bytes = f.read()
    except (IOError, OSError) as e:
        return False, {"error": f"Cannot read file: {e}"}
    
    # Build multipart form data manually
    boundary = "----WebKitFormBoundary" + str(int(time.time() * 1000))
    body = b""
    
    def add_field(name: str, value: str):
        nonlocal body
        body += f"--{boundary}\r\n".encode("utf-8")
        body += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
        body += f"{value}\r\n".encode("utf-8")
    
    def add_file_field(name: str, filename: str, data: bytes):
        nonlocal body
        body += f"--{boundary}\r\n".encode("utf-8")
        body += f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode("utf-8")
        body += b"Content-Type: application/octet-stream\r\n\r\n"
        body += data + b"\r\n"
    
    add_field("action", "upload")
    add_field("format", "json")
    add_field("filename", filename)
    add_field("filesize", str(len(file_bytes)))
    add_field("text", wikitext)
    add_field("comment", comment)
    add_field("token", token)
    add_field("ignorewarnings", "false")  # NEVER ignore warnings
    add_file_field("file", filename, file_bytes)
    body += f"--{boundary}--\r\n".encode("utf-8")
    
    try:
        req = urllib.request.Request(
            base_url,
            data=body,
            method="POST",
            headers={
                "User-Agent": credentials["contact"],
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            }
        )
        with opener.open(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, TimeoutError) as e:
        return False, {"error": f"Upload failed: {e}"}
    
    upload_data = data.get("upload", {})
    
    # Check for warnings (exists, duplicate, etc.)
    warnings = upload_data.get("warnings", {})
    if warnings:
        # Has warnings - do NOT retry, do NOT overwrite
        return False, {"upload": upload_data, "warnings": warnings}
    
    # Check result
    result = upload_data.get("result")
    if result == "Success":
        return True, {"upload": upload_data}
    else:
        return False, {"upload": upload_data}


def handle_rate_limit(response: dict) -> bool:
    """Check if response indicates rate limiting.
    
    Args:
        response: API response dict
        
    Returns:
        True if rate limited, False otherwise
    """
    if "error" in response:
        errors = response.get("error", {})
        if isinstance(errors, list):
            for err in errors:
                if err.get("code") == "ratelimited":
                    return True
        elif isinstance(errors, dict) and errors.get("code") == "ratelimited":
            return True
    return False


def get_retry_after(response: dict) -> int:
    """Get retry-after seconds from rate limit response.
    
    Args:
        response: API response dict
        
    Returns:
        Seconds to wait (default 30)
    """
    if "error" in response:
        errors = response.get("error", {})
        if isinstance(errors, dict):
            retry_after = errors.get("retry-after")
            if retry_after:
                try:
                    return int(retry_after)
                except (ValueError, TypeError):
                    pass
    return 30  # default


# =============================================================================
# Main push command
# =============================================================================

def cmd_push(argv: list[str], live: bool = False) -> int:
    """Push ready items to Wikimedia Commons.
    
    Args:
        argv: Command line arguments [folder, --filename-prefix PREFIX]
        live: If True, perform actual upload; if False, dry-run
        
    Returns:
        Exit code (0=success, 1=failure)
    """
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Upload ready items to Wikimedia Commons."
    )
    parser.add_argument("folder", help="Material folder containing pubdom.json")
    parser.add_argument(
        "--filename-prefix",
        metavar="PREFIX",
        type=str,
        help="Prefix for Commons filenames (optional: falls back to context.upload_prefix or folder name)"
    )
    parser.add_argument(
        "--live",
        action="store_true",
        default=live,
        help="Perform actual upload (default: dry-run)"
    )
    parser.add_argument(
        "--tracking-category",
        metavar="NAME",
        type=str,
        default="Uploaded with pd-checker",
        help="Tracking category name (default: 'Uploaded with pd-checker')"
    )
    parser.add_argument(
        "--no-tracking",
        action="store_true",
        help="Disable tracking category"
    )
    parser.add_argument(
        "--pdf",
        action="store_true",
        help="Upload one compiled PDF per item (pd_data/pdf/) instead of the loose page scans; SDC attaches to the PDF"
    )
    args = parser.parse_args(argv)
    
    folder = Path(args.folder)
    pubdom_path = folder / "pubdom.json"
    
    if not pubdom_path.exists():
        print(f"[push] ERROR: pubdom.json not found in {folder}", file=sys.stderr)
        return 1
    
    # Load pubdom
    try:
        pubdom = json.loads(pubdom_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        print(f"[push] ERROR: Cannot read {pubdom_path}: {e}", file=sys.stderr)
        return 1
    
    items = pubdom.get("items", [])
    if not items:
        print("[push] ERROR: No items found in pubdom.json", file=sys.stderr)
        return 1
    
    # Filter ready items
    ready_items = [
        (i, item) for i, item in enumerate(items, start=1)
        if item.get("upload", {}).get("flag") == "ready"
    ]
    
    if not ready_items:
        print(f"[push] 0 pronti su {len(items)}; la politica si imposta in fase di run: python3 -m pd_checker run <cartella> --upload-policy all, poi rilancia push.")
        return 1
    
    # Filter out items without license templates (Commons acceptance gate)
    # An item with no license template would be deleted by Commons
    # Also check: source declared, at least one category (Commons checklist)
    valid_items = []
    refused_items = []  # List of (index, reason_string)
    seen_derived = set()  # Derived Commons names claimed so far (dup check)
    
    for i, item in ready_items:
        file_path = item.get("file", "unknown")
        reasons = []
        
        # Check 1: License template present
        commons_templates = item.get("commons_templates", [])
        license_template = item.get("license_template")
        if not commons_templates and not license_template:
            reasons.append("nessun tag di licenza — Commons avvierà la cancellazione")
        
        # Check 2: Source declared
        info = item.get("information", {})
        source = info.get("source", "") if info else ""
        invalid_sources = {"", "non specificato", "da confermare", "n/d", None}
        if source in invalid_sources:
            reasons.append("fonte non dichiarata — Commons segnala i file senza fonte")
        
        # Check 3: At least one category
        categories = item.get("commons_categories", [])
        if not categories:
            reasons.append("nessuna categoria — Commons segnala i file non categorizzati")
        
        # Check 4: derived Commons name must be unique in the package —
        # content_title collisions are a data error: refused loudly, never auto-renumbered
        derived_name = derive_filename(item, "", i, len(ready_items))
        if derived_name in seen_derived:
            reasons.append(f"nome Commons derivato duplicato («{derived_name}») — content_title deve essere unico nel pacchetto")
        seen_derived.add(derived_name)
        
        if reasons:
            # Refuse with all applicable reasons
            for reason in reasons:
                print(f"[RIFIUTATO] {file_path}: {reason}")
            refused_items.append((i, reasons))
        else:
            valid_items.append((i, item))
    
    # Report refusals summary
    if refused_items:
        total_refused = len(refused_items)
        print(f"\n[push] {total_refused} item(s) rifiutati (Commons acceptance gate)")
    
    # If all items were refused, exit with code 1
    if not valid_items:
        print("\n[push] Nessun elemento pronto: tutti gli elementi non soddisfano i requisiti Commons.")
        return 1
    
    ready_items = valid_items
    
    # Validate filename prefix with resolution order:
    # 1. Explicit --filename-prefix flag
    # 2. pubdom.json upload_prefix
    # 3. context.json upload_prefix
    # 4. Sanitized folder name fallback
    prefix = args.filename_prefix
    
    if not prefix:
        # Try pubdom.json upload_prefix first
        pubdom_path = folder / "pubdom.json"
        if pubdom_path.exists():
            try:
                pubdom = json.loads(pubdom_path.read_text(encoding="utf-8"))
                if isinstance(pubdom, dict) and pubdom.get("upload_prefix"):
                    prefix = pubdom["upload_prefix"]
                    prefix_source = "pubdom.json"
            except (json.JSONDecodeError, OSError):
                pass
        
        # Try context.json if not found in pubdom.json
        if not prefix:
            from . import context as ctx_module
            folder_ctx = ctx_module.load(str(folder))
            if folder_ctx and folder_ctx.get("upload_prefix"):
                prefix = folder_ctx["upload_prefix"]
                prefix_source = "contesto"
        
        # Fallback to sanitized folder name
        if not prefix:
            prefix = folder.name
            prefix_source = "nome cartella (default)"
    else:
        prefix_source = "flag --filename-prefix"
    
    # Sanitize prefix (keep spaces, remove path separators and dangerous chars)
    import re
    # Remove path separators and null bytes
    prefix = prefix.replace('/', '_').replace('\\', '_').replace('\x00', '')
    # Remove other dangerous characters but keep spaces and most punctuation
    prefix = re.sub(r'[<>:"|?*]', '_', prefix)
    # Collapse multiple spaces
    prefix = re.sub(r' +', ' ', prefix)
    prefix = prefix.strip(' ')
    
    if not prefix:
        prefix = folder.name
        prefix_source = "nome cartella (fallback)"
    
    # Print which source the prefix came from
    print(f"[push] Prefisso nomi file: '{prefix}' (da: {prefix_source})")
    
    # For live mode, prefix is now always set (from one of the sources above)
    # No longer required as a flag
    
    # Handle live mode
    credentials = None
    opener = None
    csrf_token = None
    
    if live:
        # Get and validate credentials
        credentials = get_credentials()
        auth_method, error_msg = validate_credentials(credentials, live=True)
        
        if not auth_method:
            print(f"[push] ERROR: {error_msg}", file=sys.stderr)
            return 1
        
        # Prefer OAuth
        if auth_method == "oauth":
            print(f"[push] Using OAuth 2 bearer token", file=sys.stderr)
        else:
            print(f"[push] Using bot-password login", file=sys.stderr)
        
        # Create opener with cookie jar
        cookiejar = CookieJar()
        opener = create_opener(cookiejar)
        
        # Set User-Agent header for all requests
        if auth_method == "oauth":
            # Add Authorization header
            opener.addheaders = [
                ("User-Agent", credentials["contact"]),
                ("Authorization", f"Bearer {credentials['oauth_token']}"),
            ]
        else:
            # Login first
            success, msg = login_bot_password(opener, credentials)
            if not success:
                print(f"[push] ERROR: {msg}", file=sys.stderr)
                return 1
            print(f"[push] {msg}", file=sys.stderr)
            
            # Update opener headers after login
            opener.addheaders = [("User-Agent", credentials["contact"])]
        
        # Get CSRF token
        csrf_token, error_msg = get_csrf_token(opener, credentials)
        if not csrf_token:
            print(f"[push] ERROR: {error_msg}", file=sys.stderr)
            return 1
        print(f"[push] CSRF token obtained", file=sys.stderr)
    
    # Determine tracking category
    if args.no_tracking:
        tracking_category = None
    else:
        tracking_category = args.tracking_category
    
    # Process items - upload ALL images per item (front + back + any further sides)
    pdf_mode = getattr(args, "pdf", False)
    print(f"\n== Push: {folder.name} ==")
    print(f"Items pronti: {len(ready_items)}")
    print(f"Modalità: {'LIVE' if live else 'DRY-RUN'}{' — PDF' if pdf_mode else ''}")
    print(f"Prefix: {prefix}")
    print(f"Tracking category: {tracking_category if tracking_category else 'disabled'}")
    print()
    
    results = []
    total_items = len(ready_items)
    
    # For live mode: pre-check existing files in batches
    if live:
        # Collect all planned filenames for pre-check
        planned_titles = []
        for item_num, item in ready_items:
            if pdf_mode:
                from .newspdf import safe_name
                _facts = item.get("extracted_facts") or {}
                _safe = safe_name(_facts.get("content_title") or Path(item.get("file", "")).stem)
                # Direttiva 2026-12-02: il nome del PDF e' il solo titolo
                # del contenuto — nessun prefisso d'archivio incollato.
                planned_titles.append(f"{_safe}.pdf")
                continue
            images = item.get("images") or []
            if not images:
                images = [item.get("file", "")] if item.get("file") else []
            
            for side_idx, img_path_str in enumerate(images):
                # Derive filename for this side
                if side_idx == 0:
                    filename = derive_filename(item, prefix, item_num, total_items)
                else:
                    # Retro side: derive base name then add retro suffix
                    base_filename = derive_filename(item, prefix, item_num, total_items)
                    # Replace extension to add retro suffix
                    stem = Path(base_filename).stem
                    ext = Path(base_filename).suffix
                    if side_idx == 1:
                        filename = f"{stem} (retro){ext}"
                    else:
                        k = side_idx  # 2, 3, ...
                        filename = f"{stem} (retro {k}){ext}"
                
                planned_titles.append(filename)
        
        # Pre-check all planned titles in ONE API query
        if planned_titles:
            existing_titles = _check_existing_files(opener, planned_titles, credentials)
            if existing_titles:
                for existing_name in sorted(existing_titles):
                    print(f"[PRE-CHECK] già esistente su Commons: {existing_name}")
            else:
                print("[PRE-CHECK] nessun file già esistente su Commons")
    
    for item_num, item in ready_items:
        file_path = item.get("file", "")
        facts = item.get("extracted_facts") or {}
        image_names = facts.get("images") or []
        
        # PDF mode: one compiled PDF per item is THE file; SDC attaches to
        # the PDF. The scan JPGs are never uploaded in this mode.
        if pdf_mode:
            from .newspdf import safe_name
            safe = safe_name(facts.get("content_title") or Path(file_path).stem)
            pdf_path = folder / "pd_data" / "pdf" / f"{safe}.pdf"
            # Direttiva 2026-12-02: nome su Commons = solo il titolo del
            # giornale, senza prefisso d'archivio.
            pdf_filename = f"{safe}.pdf"
            if not pdf_path.exists():
                print(f"[SKIP] {file_path}: PDF non trovato ({pdf_path}) — compila con 'pd_checker pdf'")
                results.append({"item": item_num, "status": "skip", "reason": "pdf not found"})
                continue
            wikitext = build_wikitext(item, other_versions=None, tracking_category=tracking_category)
            comment = "Upload da pd-checker (PDF compilato dalle scansioni d'archivio)"
            if live:
                if pdf_filename in existing_titles:
                    print(f"[SKIP] {pdf_filename}: gia' presente su Commons — non toccato")
                    results.append({"item": item_num, "status": "exists", "filename": pdf_filename})
                else:
                    print(f"[UPLOAD] {pdf_filename}...")
                    success, response = upload_file(opener, pdf_path, pdf_filename, wikitext, comment, csrf_token, credentials)
                    if success:
                        print(f"  OK: {pdf_filename}")
                        results.append({"item": item_num, "status": "success", "filename": pdf_filename})
                    else:
                        error_detail = response.get("error", "unknown error") if isinstance(response, dict) else str(response)
                        print(f"  FAILED: {error_detail}")
                        results.append({"item": item_num, "status": "failed", "error": str(error_detail), "filename": pdf_filename})
                time.sleep(0.5)
            else:
                print(f"[DRY-RUN] {pdf_filename}")
                print(f"  File: {pdf_path}")
                for line in wikitext.split("\n")[:10]:
                    print(f"    {line}")
                if len(wikitext.split("\n")) > 10:
                    print(f"    ... ({len(wikitext.splitlines()) - 10} righe successive)")
                print(f"  Comment: {comment}")
                print()
                results.append({"item": item_num, "status": "dry-run", "filename": pdf_filename})
            statements = (item.get("wikidata") or {}).get("statements", [])
            if live:
                pdf_uploaded = any(
                    r.get("item") == item_num and r.get("status") == "success" and r.get("filename") == pdf_filename
                    for r in results
                )
                if pdf_uploaded or pdf_filename in existing_titles:
                    _attach_sdc_claims(opener, statements, pdf_filename, item_num, csrf_token, credentials)
                else:
                    eligible = _sdc_eligible(statements)
                    if eligible:
                        print(f"[SDC] {pdf_filename}: file non su Commons, {eligible} claim non aggiunti")
            else:
                eligible = _sdc_eligible(statements)
                if eligible:
                    print(f"[SDC] {pdf_filename}: {eligible} claim dal pacchetto (in --live aggiunti solo se mancanti)")
            continue
        
        # Fallback: no images in the facts — probe the file field (and its retro twin)
        if not image_names:
            if file_path:
                probe = folder / Path(file_path).name
                if probe.exists():
                    image_names = [str(probe.absolute())]
                    stem = Path(file_path).stem
                    suffix = Path(file_path).suffix
                    retro_probe = folder / f"{stem.replace('_fronte', '_retro')}{suffix}"
                    if retro_probe.exists():
                        image_names.append(str(retro_probe.absolute()))
            if not image_names:
                print(f"[SKIP] {file_path}: no images")
                results.append({"item": item_num, "status": "skip", "reason": "no images"})
                continue
        
        # Front filename first: both the upload plan and the structured-data
        # attach below need it, even when the local source image is gone
        # (file already on Commons, sources pruned after publication).
        front_filename = derive_filename(item, prefix, item_num, total_items)
        front_stem = Path(front_filename).stem
        ext = Path(front_filename).suffix

        # Resolve every image to an existing path (the upload needs the files)
        sides = []
        for side_idx, name in enumerate(image_names):
            img_path = _resolve_image_path(folder, name)
            if img_path is None:
                print(f"[SKIP] {file_path} (side {side_idx + 1}): image not found ({name})")
            else:
                sides.append((side_idx, img_path))
        if not sides:
            results.append({"item": item_num, "status": "skip", "reason": "image not found"})
        
        # Plan side filenames: the wikitext of each side must link to the others
        planned = []
        for side_idx, img_path in sides:
            if side_idx == 0:
                planned.append((side_idx, img_path, front_filename))
            elif side_idx == 1:
                planned.append((side_idx, img_path, f"{front_stem} (retro){ext}"))
            else:
                planned.append((side_idx, img_path, f"{front_stem} (retro {side_idx}){ext}"))
        
        # Bidirectional data link (|other_versions=): front<->retro
        front_other = None
        if len(planned) > 1:
            front_other = f"Retro: [[:File:{planned[1][2]}|{planned[1][2]}]]"
        main_wikitext = build_wikitext(item, other_versions=front_other, tracking_category=tracking_category)
        
        # Build wikitext for the main/retro files (with the data link to the front)
        for side_idx, img_path, filename in planned:
            if side_idx == 0:
                wikitext = main_wikitext
            else:
                wikitext = build_retro_wikitext(
                    item, front_filename,
                    other_versions=f"Fronte: [[:File:{front_filename}|{front_filename}]]",
                    tracking_category=tracking_category,
                )
            
            # Upload comment
            comment = "Upload da pd-checker"
            
            # Check if file already exists (live mode only)
            if live and planned_titles:
                if filename in existing_titles:
                    print(f"[SKIP] {filename}: già presente su Commons — non toccato")
                    results.append({"item": item_num, "status": "exists", "filename": filename})
                    continue
            
            if live:
                # Perform upload
                print(f"[UPLOAD] {filename}...")
                success, response = upload_file(
                    opener, img_path, filename, wikitext, comment, csrf_token, credentials
                )
                
                if success:
                    print(f"  OK: {filename}")
                    results.append({"item": item_num, "status": "success", "filename": filename, "side": side_idx + 1})
                else:
                    # Check for warnings (exists/duplicate)
                    warnings = response.get("warnings", {})
                    if warnings:
                        # Extract warning type
                        warning_types = list(warnings.keys())
                        print(f"  WARNING: {', '.join(warning_types)} - NOT overwritten")
                        results.append({
                            "item": item_num,
                            "status": "warning",
                            "filename": filename,
                            "warnings": warning_types,
                            "side": side_idx + 1
                        })
                    else:
                        error = response.get("error", "unknown error")
                        print(f"  FAILED: {error}")
                        results.append({"item": item_num, "status": "failed", "error": str(error), "side": side_idx + 1})
                
                # Small sleep between uploads
                time.sleep(0.5)
                
                # Check for rate limiting
                if handle_rate_limit(response):
                    retry_after = get_retry_after(response)
                    print(f"[RATE LIMIT] Waiting {retry_after}s...")
                    time.sleep(retry_after)
            else:
                # Dry-run: print plan
                print(f"[DRY-RUN] {filename}")
                print(f"  File: {img_path}")
                print(f"  Wikitext:")
                for line in wikitext.split("\n")[:10]:
                    print(f"    {line}")
                if len(wikitext.split("\n")) > 10:
                    print(f"    ... ({len(wikitext.split(chr(10))) - 10} more lines)")
                print(f"  Comment: {comment}")
                print()
                results.append({"item": item_num, "status": "dry-run", "filename": filename, "side": side_idx + 1})

        # SDC (structured data): the item's package claims attach to the front
        # file only, after its sides are done — missing claims only, existing
        # claims are never touched nor duplicated. Items whose local files are
        # absent are skipped entierely: no upload, no SDC (owner rule 2026-11-27).
        if sides:
            statements = (item.get("wikidata") or {}).get("statements", [])
            front_uploaded = any(
                r.get("item") == item_num and r.get("status") == "success" and r.get("filename") == front_filename
                for r in results
            )
            if live and (front_uploaded or front_filename in existing_titles):
                _attach_sdc_claims(opener, statements, front_filename, item_num, csrf_token, credentials)
            elif live:
                eligible = _sdc_eligible(statements)
                if eligible:
                    print(f"[SDC] {front_filename}: file non su Commons, {eligible} claim non aggiunti")
            else:
                eligible = _sdc_eligible(statements)
                if eligible:
                    print(f"[SDC] {front_filename}: {eligible} claim dal pacchetto (in --live aggiunti solo se mancanti)")
    
    # Summary
    print("\n== Summary ==")
    success_count = sum(1 for r in results if r["status"] == "success")
    warning_count = sum(1 for r in results if r["status"] == "warning")
    failed_count = sum(1 for r in results if r["status"] == "failed")
    skip_count = sum(1 for r in results if r["status"] == "skip")
    exists_count = sum(1 for r in results if r["status"] == "exists")
    dry_run_count = sum(1 for r in results if r["status"] == "dry-run")
    
    if live:
        print(f"Success:   {success_count}")
        print(f"Warnings:  {warning_count} (NOT overwritten)")
        print(f"Exists:    {exists_count} (pre-checked, skipped)")
        print(f"Failed:    {failed_count}")
        print(f"Skipped:   {skip_count}")
    else:
        print(f"Dry-run:   {dry_run_count} files planned")
    
    # Return non-zero if any failures in live mode
    if live and (failed_count > 0 or warning_count > 0):
        return 1
    return 0


def _check_existing_files(opener: urllib.request.OpenerDirector, titles: list[str], credentials: dict[str, str | None]) -> set[str]:
    """Check which files already exist on Commons (batch query).
    
    Args:
        opener: Opener with cookie jar
        titles: List of filenames to check (without 'File:' prefix)
        credentials: Dict with 'contact'
        
    Returns:
        Set of titles that already exist
    """
    if not titles:
        return set()
    
    base_url = "https://commons.wikimedia.org/w/api.php"
    
    # Batch all titles in ONE query
    # MediaWiki API has a limit on batch size; chunk if needed
    BATCH_SIZE = 50
    existing = set()
    
    for i in range(0, len(titles), BATCH_SIZE):
        batch = titles[i:i + BATCH_SIZE]
        titles_param = "|".join(f"File:{t}" for t in batch)
        
        params = {
            "action": "query",
            "prop": "imageinfo",
            "iiprop": "sha1",
            "titles": titles_param,
            "format": "json",
        }
        url = f"{base_url}?{urllib.parse.urlencode(params)}"
        
        try:
            req = urllib.request.Request(url, headers={"User-Agent": credentials["contact"]})
            with opener.open(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, TimeoutError) as e:
            print(f"[PRE-CHECK WARNING] Query failed: {e}")
            continue
        
        # Extract existing pages
        pages = data.get("query", {}).get("pages", {})
        for page_id, page_data in pages.items():
            # MediaWiki batch queries number MISSING pages -1, -2, -3…:
            # the pageid alone is not existence evidence, the "missing" flag is.
            if "missing" in page_data:
                continue
            title = page_data.get("title", "")
            if title.startswith("File:"):
                existing.add(title[5:])  # Remove "File:" prefix
    
    return existing


# =============================================================================
# Structured Data on Commons (SDC): attach the package statements to the front
# file entity (M<pageid>) after upload. Only cache-verified QIDs and complete
# time statements are eligible; existing claims are never duplicated.
# =============================================================================

_SDW_CALENDAR = "http://www.wikidata.org/entity/Q1985727"  # proleptic Gregorian


def _item_datavalue(qid: str) -> dict:
    # Canonical Wikibase serialization: the write API (wbeditentity) rejects the
    # flat form — "Not an array or missing the key \"type\"" is the symptom.
    return {
        "value": {"entity-type": "item", "id": qid, "numeric-id": int(qid[1:])},
        "type": "wikibase-entityid",
    }


def _claim_from_statement(stmt: dict) -> tuple[dict | None, str]:
    """Map one package statement to an SDC claim. Returns (claim, skip-reason)."""
    prop = stmt.get("property") or ""
    if not prop.startswith("P"):
        return None, f"proprieta' non valida: {prop!r}"
    if stmt.get("qid"):
        mainsnak = {"snaktype": "value", "property": prop, "datavalue": _item_datavalue(stmt["qid"])}
    elif stmt.get("time") and stmt.get("precision"):
        mainsnak = {
            "snaktype": "value", "property": prop,
            "datavalue": {
                "value": {
                    "time": stmt["time"], "precision": stmt["precision"],
                    "timezone": 0, "before": 0, "after": 0, "calendarmodel": _SDW_CALENDAR,
                },
                "type": "time",
            },
        }
    else:
        return None, "senza QID ne' data completa"
    claim = {"mainsnak": mainsnak, "type": "statement"}
    qualifiers = [
        {"snaktype": "value", "property": "P1480", "datavalue": _item_datavalue(qual["qid"])}
        for qual in (stmt.get("qualifiers") or [])
        if qual.get("property") == "P1480" and qual.get("qid")
    ]
    if qualifiers:
        claim["qualifiers"] = qualifiers
    return claim, ""


def _sdc_eligible(statements: list) -> int:
    """Statements eligible for SDC (offline count for dry-run plans)."""
    return sum(1 for stmt in statements if _claim_from_statement(stmt)[0] is not None)


def _existing_mainsnaks(claims: dict) -> set:
    """Signature set of existing SDC claims: (property, value-key)."""
    signatures = set()
    for prop, claim_list in (claims or {}).items():
        for claim in claim_list:
            dv = ((claim.get("mainsnak") or {}).get("datavalue")) or {}
            if dv.get("type") == "wikibase-entityid":
                signatures.add((prop, dv.get("value", {}).get("id", "")))
            elif dv.get("type") == "time":
                signatures.add((prop, dv.get("value", {}).get("time", "")))
    return signatures


def _missing_claims(statements: list, existing: set) -> tuple[list, list]:
    """Split statements into (new_claims, skip_reasons) against existing claims."""
    new_claims, skipped = [], []
    for stmt in statements:
        claim, reason = _claim_from_statement(stmt)
        if claim is None:
            skipped.append(f"{stmt.get('property', '?')} ({reason})")
            continue
        snak = claim["mainsnak"]
        value = snak["datavalue"]["value"].get("id") or snak["datavalue"]["value"].get("time")
        if (snak["property"], value) in existing:
            skipped.append(f"{snak['property']} (gia' su Commons: {value})")
            continue
        new_claims.append(claim)
    return new_claims, skipped


def _pageid_for_title(opener: urllib.request.OpenerDirector, title: str, credentials: dict) -> int | None:
    """Commons pageid of a File: title, or None if missing."""
    params = {
        "action": "query", "titles": f"File:{title}",
        "prop": "info", "format": "json",
    }
    url = f"https://commons.wikimedia.org/w/api.php?{urllib.parse.urlencode(params)}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": credentials["contact"]})
        with opener.open(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        page = next(iter(data.get("query", {}).get("pages", {}).values()))
        return page.get("pageid") if "missing" not in page else None
    except (urllib.error.URLError, json.JSONDecodeError, StopIteration, TimeoutError) as e:
        print(f"[SDC WARNING] query pageid fallita ({title}): {e}", file=sys.stderr)
        return None


def _sdc_claims_now(opener: urllib.request.OpenerDirector, entity_id: str, credentials: dict) -> dict:
    """Current SDC claims of a Commons file entity (empty dict on failure)."""
    params = {
        "action": "wbgetentities", "ids": entity_id,
        "props": "claims", "format": "json",
    }
    url = f"https://commons.wikimedia.org/w/api.php?{urllib.parse.urlencode(params)}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": credentials["contact"]})
        with opener.open(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data.get("entities", {}).get(entity_id, {}).get("claims", {})
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as e:
        print(f"[SDC WARNING] lettura claims fallita ({entity_id}): {e}", file=sys.stderr)
        return {}


def _attach_sdc_claims(
    opener: urllib.request.OpenerDirector,
    statements: list,
    front_filename: str,
    item_num: int,
    csrf_token: str,
    credentials: dict,
) -> tuple[int, int]:
    """Attach the item's missing SDC claims to its front file on Commons.

    Returns (added, skipped). Never touches the file page or existing claims.
    """
    pageid = _pageid_for_title(opener, front_filename, credentials)
    if pageid is None:
        print(f"[SDC] {front_filename}: file non trovato su Commons, claims non aggiunti")
        return 0, 0
    entity_id = f"M{pageid}"
    existing = _existing_mainsnaks(_sdc_claims_now(opener, entity_id, credentials))
    new_claims, skipped = _missing_claims(statements, existing)
    for reason in skipped:
        print(f"[SDC]         - {reason}")
    if not new_claims:
        print(f"[SDC] {front_filename}: nessun claim da aggiungere")
        return 0, len(skipped)
    body = urllib.parse.urlencode({
        "action": "wbeditentity",
        "id": entity_id,
        "data": json.dumps({"claims": new_claims}),
        "summary": "Structured data from pd-checker package",
        "token": csrf_token,
        "format": "json",
    }).encode()
    req = urllib.request.Request(
        "https://commons.wikimedia.org/w/api.php",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with opener.open(req, timeout=60) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as e:
        print(f"[SDC ERRORE] {front_filename}: {e}", file=sys.stderr)
        return 0, len(skipped)
    if "error" in result:
        print(f"[SDC ERRORE] {front_filename}: {result['error'].get('info', '?')}", file=sys.stderr)
        return 0, len(skipped)
    print(f"[SDC] {front_filename}: {len(new_claims)} claim aggiunti a {entity_id}")
    return len(new_claims), len(skipped)


def build_retro_wikitext(item: dict, main_filename: str, other_versions: str | None = None, tracking_category: str | None = "Uploaded with pd-checker") -> str:
    """Build wikitext for a retro (back/further side) file.
    
    Args:
        item: Item dict with 'information', 'commons_templates', 'commons_categories'
        main_filename: The main file's filename (for the backlink)
        other_versions: value for the |other_versions= field (the data link to
            the front side)
        tracking_category: Category tag for tool uploads; None disables tracking.
            Default: "Uploaded with pd-checker"
    
    Returns:
        Wikitext string for the retro file description page
    """
    lines = []
    
    # {{Information}} template with retro description
    info = item.get("information", {})
    date = info.get("date", "")
    source = info.get("source", "{{Self-scanned}}")
    author = info.get("author", "")
    author_role = item.get("extracted_facts", {}).get("author_role", "")
    publisher = item.get("extracted_facts", {}).get("publisher", "")
    
    # Handle author: same logic as build_wikitext
    author_from_info = info.get("author", "")
    if author_role in ("printer", "publisher") or any(
        marker in (author_from_info or "").lower()
        for marker in ["stab.", "tipografia", "arti grafiche", "stamperia", "editore"]
    ):
        author_display = "{{unknown|author}}"
    else:
        author_display = author_from_info if author_from_info else "{{unknown|author}}"
    
    # Build retro description
    retro_description = f"Retro della cartolina [[:File:{main_filename}|{main_filename}]]"
    
    # Build Information template
    lines.append("{{Information")
    lines.append(f" |description={retro_description}")
    lines.append(f" |date={date if date else 'n/d'}")
    lines.append(f" |source={source}")
    lines.append(f" |author={author_display}")
    lines.append(" |permission=")
    if other_versions:
        lines.append(f" |other_versions={other_versions}")
    lines.append("}}")
    lines.append("")
    
    # License templates (same as main file)
    license_templates = item.get("commons_templates", [])
    for template in license_templates:
        lines.append(template)
    if license_templates:
        lines.append("")
    
    # Source template (same as main file)
    source_template = item.get("source_template", "{{Self-scanned}}")
    lines.append(source_template)
    lines.append("")
    
    # Caveat templates (same as main file)
    caveat_templates = item.get("caveat_templates", [])
    for template in caveat_templates:
        lines.append(template)
    if caveat_templates:
        lines.append("")
    
    # Categories (same as main file)
    categories = item.get("commons_categories", [])
    for cat in categories:
        lines.append(f"[[{cat}]]")
    
    # Tracking category (tool-seeded, appears after user categories)
    if tracking_category:
        lines.append(f"[[Category:{tracking_category}]]")
    
    return "\n".join(lines)
