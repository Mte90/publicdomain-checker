---
name: pd_checker
description: Use when determining whether archive material (photographs, postcards, letters, newspapers, manuscripts) is in the public domain under Italian, UK or Vatican law, or when triaging a folder of images before a Wikimedia Commons upload. Asks for the folder's context first, extracts text from each item, applies the copyright rules deterministically per country of origin, correlates items into sets, and renders a static HTML dashboard with suggestions.
---

# pd_checker — Italian/UK/Vatican public-domain checker

## AGENT INSTRUCTION — Country of Origin & Language/Place Suggestions

**Determine the material's language and any place evidence (printed place, postmark city, publisher).
If the country of origin is not certain, propose the candidate jurisdictions returned by `country_suggest` and mark the item for human review — never assert a country silently.**

### How it works

When `country_of_origin` is missing or empty:
1. **Extract language** from `translation_lang` or `visible_text_lang` (ISO 639-1 codes)
2. **Extract place evidence** from `visible_text`, `postmark.city`, `publisher`
3. **Call `country_suggest.suggest()`** to get ranked candidates with reasons and confidence
4. **Record candidates** in `verdict["country_candidates"]` — never auto-select one
5. **Display in report** — show "Paese ipotizzato" section when candidates exist and no country was declared

### Candidate rules (deterministic)

**Language hints (ISO 639-1):**
- `it` → IT (medium confidence)
- `en` → GB **and** US (both listed, low confidence)
- `la` → VA and IT (low confidence)
- `fr` → FR (medium confidence)
- `de` → DE (medium confidence)
- `es` → ES (medium confidence)
- `pt` → PT (medium confidence)
- `nl` → NL (medium confidence)

**Place names (override/extend language hints):**
- Roma, Perugia, Milano, Napoli, Firenze → IT
- Londra, London, Edinburgh → GB
- "Città del Vaticano", Vatican, "Città del Vaticano" → VA
- New York, Chicago, Boston → US
- Paris → FR
- München, Berlin → DE

**Publisher heuristics:**
- A publisher string containing a place name adds that country (e.g., "Stab.
  Sansaini - Roma" → IT)

**Confidence levels:**
- Language maps to multiple countries → low
- Language maps to one country → medium
- Language + place agree → high
- Place only (no language) → medium

### CLI usage

```bash
# Language-based suggestion
python3 -m pd_checker suggest-country --language en
# → GB and US candidates (low confidence)

# Place-based suggestion
python3 -m pd_checker suggest-country --postmark "Londra 24 X/XI"
# → GB, medium confidence

# Combined (language + place agree)
python3 -m pd_checker suggest-country --language en --postmark "Londra 24 X/XI"
# → GB (high confidence), US (low confidence)
```

---

## What this does

For a folder of archive material, decide — per item — whether it is in the public domain under the law of its **country of origin**, and render a static HTML dashboard for human review.

Three jobs, kept separate:

- **Folder context** (asked of the user): provenance, rights-holder, country, period, known authors.
  The tool must not analyse files cold — context is what turns raw verdicts into *suggestions*.
- **Fact extraction** (a vision model): reads each image — dates, names, text, classification — with a confidence.
- **Legal evaluation** (`rules.py`): deterministic, versioned rule tables.
  Never calls a model, so identical facts yield the identical verdict.

Never let the model decide the law.
The model extracts facts; the engine decides.

## Step 0 — Ask for folder context (do this first)

For each material folder, look for `<folder>/context.json`. **If it is absent, ask the user** for at least: what the folder is / its provenance, who holds the rights (private / company / institution / Holy See), the country of origin, the approximate period, and any known authors with their death years.
Then write `context.json`:

```json
{
  "folder": "...", "collection": "...", "provenance": "...",
  "rights_holder": "private|company|public_body|publisher|holy_see|null",
  "country_of_origin": "IT|GB|VA",
  "period": [1920, 1955],
  "upload_prefix": "Concorso Vittoria del Grano",
  "notes": "...",
  "known_authors": {"Nome Cognome": 1955}
}
```

Context is advisory: it fills gaps (country, holder, single-year period, author death years) and drives the suggestions panel.
It never overrides a fact that extraction read directly from the image.
The `provenance` value is copied verbatim into `|source=` of every uploaded file: keep it a short archive attribution only (e.g. "Archivio di Daniele Scasciafratte") — never a folder inventory or an item description, which would be out of context on Commons.
`categories` in the context are only the folder-level FALLBACK: content-based categories declared per item in facts `commons_categories` take precedence (review loop: "Categorie per contenuto").

`provenance` becomes Commons `|source=` verbatim for every item of the folder: ALWAYS a short archive attribution ("Archivio di Daniele Scasciafratte") — never a folder inventory or a content description, which would be out of context on single items.

Also record the models used in `<folder>/run.json`, so the dashboard can cite them (provenance):

```json
{
  "generated": "YYYY-MM-DD",
  "rule_table_version": "...",
  "registry": [
    {"role": "Estrazione fatti (vision)", "provider": "...", "model": "..."},
    {"role": "Valutazione / verdetto", "provider": "-", "model": "pd_checker (deterministico)"}
  ],
  "notes": "..."
}
```

The dashboard renders this as a "Modelli e riferimenti" panel.
Take each model from the runtime: the agent's own model is exposed by the runtime, and the per-subagent models come from the opencode agent config (`oh-my-opencode-slim.json`, preset).
The legal verdict itself never uses a model.

## Main entry point

Use the unified CLI for all operations:

```
python3 -m pd_checker <subcommand>
```

| Subcommand | Description | Network |
|------------|-------------|---------|
| `run <folder>` | Run the whole pipeline (context → engine → wikidata → correlate → report → consolidate) | No |
| `status <folder>` | Read `pubdom.json` and print a one-screen summary | No |
| `validate <folder>` | Check templates and entities in `verdicts.json` (offline) | No |
| `preflight <folder> [--offline]` | Validate upload package before Commons upload (SHA1, duplicates, completeness) | Yes (default), No with `--offline` |
| `push <folder> [--live] [--filename-prefix PREFIX]` | Upload ready items to Wikimedia Commons; after upload (and for our files already on Commons) it also attaches the package's structured data as SDC claims — missing ones only, idempotent; items without local files are skipped entirely | No (dry-run), Yes with `--live` |
| `ocr <folder> [--file NAME]... [--apply] [--fine-grid] [--pre-scale]` | OCR transcription of the folder's scans via the regolo chat endpoint (default `mistral-small-4-119b`, tiled for large pages); `--apply` writes `ocr_texts` into facts.json; `--fine-grid` = 2-column tile grid for degraded/dense pages, `--pre-scale` = one request per page for large-print booklets | Yes |
| `suggest-country [--language CODE] [--text TEXT] [--postmark TEXT] [--publisher TEXT]` | Ranked candidate jurisdictions from language/place/publisher evidence (the deterministic engine applies the same suggestions automatically when the country is undeclared) | No |
| `verify-live <folder>` | Verify templates live against Commons API | Yes |
| `update` | Refresh Commons template and Wikidata entity catalogs | Yes |
| `resolve <name> [--live] [--confirm QID]` | Cache-first entity resolution; `--live` searches Wikidata with an exact-match guard and caches the outcome (found / not_found / ambiguous); `--confirm` caches a human-confirmed QID after candidate review (fetches labels live, refuses invalid/missing QIDs) | `--live`/`--confirm` |
| `create-entity <folder> [--live]` | Create Wikidata items for entities_to_create (source gate: no source_url → skipped; P31 validation against catalog) | `--live` only |
| `templates-enrich` | Enrich template catalog with category metadata (network) | Yes |
| `templates-suggest` | Suggest templates by country/anonymous/restrictions (offline) | No |
| `templates-search <term>` | Search templates by name or category (offline) | No |

```bash
# Run the whole pipeline
python3 -m pd_checker run Cardinale-Del-Val

# Check status
python3 -m pd_checker status Cardinale-Del-Val

# Validate templates and entities
python3 -m pd_checker validate Cardinale-Del-Val

# Preflight check before upload (live duplicate check)
python3 -m pd_checker preflight Cardinale-Del-Val

# Preflight check offline (no network)
python3 -m pd_checker preflight Cardinale-Del-Val --offline

# Validate templates and entities
python3 -m pd_checker validate Cardinale-Del-Val

# Update catalogs (requires network)
python3 -m pd_checker update

# Resolve a name to QID
python3 -m pd_checker resolve "Rafael Merry del Val"
# → Q507540

# Enrich template catalog with categories (run once)
python3 -m pd_checker templates-enrich

# Suggest templates for Italian works
python3 -m pd_checker templates-suggest --country IT

# Suggest anonymous templates for EU works
python3 -m pd_checker templates-suggest --country EU --anonymous

# Search for templates by name or category
python3 -m pd_checker templates-search "Italy"
```

### Advanced / direct use

The package is seven modules; the library ones are internal steps run by the pipeline:

- `rules.py` — deterministic legal evaluation (Italy, United Kingdom, Vatican).
- `catalogs.py` — Commons template, Wikidata entity, QID-cache and category-cache access.
- `context.py` — folder context, country suggestion and series correlation.
- `wikidata.py` — Commons/Wikidata statement building.
- `report.py` — dashboard generation.
- `ocr.py` — the regolo OCR transcription script (writes `ocr_texts`).
- `__main__.py` — the CLI, the pipeline orchestration and the upload preflight.

Import them directly instead of shelling out, e.g. `from pd_checker import rules`.

### Template selection workflow

**Before choosing a template, ALWAYS use the suggestion tools — never hand-write a tag:**

1. **Enrich the template catalog with categories** (requires network, run once):
   ```bash
   python3 -m pd_checker templates-enrich
   ```
This fetches real category metadata from Wikimedia Commons for every template in the catalog and populates the `meta` section in `commons_templates.json`.

**Note**: The MediaWiki API has strict rate limits.
The command uses small batches (~5 templates) with:
   - **2-second delay** between successful batches (paces requests to avoid 429s)
   - **Retry-After header** honored on HTTP 429 (falls back to 10s/20s/30s exponential backoff)
   - **Incremental saves** after each batch (partial runs preserve progress)
   - **3 retries** on 429 before failing

For large catalogs (1357+ templates), this may take several minutes.
If interrupted, re-running will continue from the last saved state.

2. **Use `templates-suggest` to find the right template** for your case:
   ```bash
   # Italian work
   python3 -m pd_checker templates-suggest --country IT
   
   # Anonymous EU work
   python3 -m pd_checker templates-suggest --country EU --anonymous
   
   # Non-copyright restrictions
   python3 -m pd_checker templates-suggest --restrictions
   
   # UK work with anonymous templates
   python3 -m pd_checker templates-suggest --country GB --anonymous
   ```

3. **Use `templates-search` to find templates by keyword**:
   ```bash
   python3 -m pd_checker templates-search "Italy"
   python3 -m pd_checker templates-search "anonymous"
   ```

This ensures every suggested tag exists in the real Commons catalog with verified categories.

## Preflight check before upload

**Before uploading to Wikimedia Commons, run the preflight validator** to ensure the package is ready:

```bash
# Live check (includes duplicate detection on Commons)
python3 -m pd_checker preflight <folder>

# Offline check (no network, only local validation)
python3 -m pd_checker preflight <folder> --offline
```

The preflight performs these checks for each item:

1. **SHA1 computation** — Computes the SHA1 hash of each image file (Commons publishes SHA1 for every file)
2. **Duplicate detection** — Queries the Commons API to check if any file already exists (by SHA1)
3. **Licence tags** — Validates that all licence templates exist in the catalog
4. **Categories** — Checks that categories exist in the cache (offline, no network)
5. **Wikidata entities** — Validates that QIDs exist in the entity catalog
6. **{{Information}} completeness** — Ensures `description`, `date`, `source`, and `author` are non-empty
7. **Consistency** — Verifies `upload.flag` is `ready` and unknown fields are empty

**Output**: Per-item `READY` or `BLOCKED` with explicit reasons, plus a summary (N ready, M blocked).
Exit code is 1 if any item is blocked.

**Important**: The preflight is read-only and does NOT perform the actual upload.
The real upload requires a Wikimedia Commons account, a conscious human decision, and credentials via the `push` subcommand (see below).

The preflight exists so a human can see, before publishing, exactly what would be uploaded and what is missing.
It never mutates anything.

## Naming Commons files

**Every item gets a content-themed Commons filename, authored by the extraction step as `content_title` in facts.json.
The name answers “what IS this file” — never “which folder does it come from”.
The tool appends the annata (the item's operative reference year) automatically at derivation time — but only when the title does not already contain it: a dated newspaper title like "La Fiamma, 30 ottobre 1921" stays single-year (owner report 2026-12-02).**

- **Content formula** (when `content_title` is set): `<content_title> <year>.png` and `<content_title> <year> (retro).png`, with the year omitted when already present in the title.
  The `upload_prefix` is NOT glued to a content-titled name.
- **No reference year**: the year part is simply omitted — never an empty gap.
- **Retro sides**: always get the ` (retro)` suffix and their own minimal page, cross-linked via `other_versions`.
- **Uniqueness**: `content_title` values MUST be unique within the package — they are the filename stems.
- **Reproductions of third-party artwork**: a card that reproduces an
  illustration, drawing or painting by a CREDITED outside author is
  `photo_classification: artistic` with that author and his death in facts,
  and NEVER carries an `owner_verdict` — the archive owner declares his own
  material, not someone else's artwork (Matania/Piacentini/Despujols
  precedent; owner corrections). An unattributable plate signature
  (a bare sigla like «Matteoda») routes as pseudonymous: anonymous, no author,
  70 years from publication.
  Rights-holder verification (owner directive: «verifica i proprietari
  dei diritti in caso non li trovi metti PD»): for third-party publishers,
  research
  the firm's fate (registers, period directories as primary sources); when no
  successor or claimant is traceable the owner declares PD and the research summary
  goes in the description — noting that publication+70 terms expire regardless.
- **Sanitization**: `derive_filename` rewrites the editorial colon style
  (`Titolo: dettaglio`) to the archive dash style (`Titolo - dettaglio`)
  and replaces every MediaWiki-forbidden character (: / \ ? * " < > [ ] { } | #)
  with a dash, so the derived Commons filename is always a valid title.
  The uploader sets the context `upload_prefix` for every package so the
  dashboard can plan the filenames; with content-titled names the prefix is
  used by the resolver and by the legacy fallback scheme, never glued.
  `push` refuses an item whose derived name duplicates an earlier item's (`[RIFIUTATO] … content_title deve essere unico nel pacchetto`): fix the title in facts.json, never let two files share a stem.
- **Writing good titles**: name the specific subject first — document type + issuer/protagonist, or the depicted event (“Tessera di riconoscimento militare Vecchiarelli”, “Invito Quirinale celebrazioni Mazzini”, “Locandina "Ave Maria"
  - Rieti”).
    Keep it short (≤ 60 characters); plain letters, digits, spaces, hyphens; Italian; unique per package.

**upload_prefix is the legacy fallback**, used only for items WITHOUT a `content_title`:
- **Single-item folders**: `<prefix> <year>.png` and `<prefix> <year> (retro).png` (no numeric index).
- **Multi-item folders**: `<prefix> <year> - <n>.png` / `<prefix> <year> - <n> (retro).png` — if a collection may grow, number from the start.
- Prefer a descriptive name from the content (e.g., `Concorso Vittoria del Grano` from the collection title)
- Never use the bare folder name (meaningless)
- Do NOT put the year inside upload_prefix — the tool appends the annata from the item's operative reference year (estimates included); the page's date evidence documents the confidence
- The folder name remains only the mechanical last-resort fallback

## entities_to_create

When a named entity (author, publisher, etc.) ends QID-less with cache state `not_found` or `ambiguous`, the package carries an `entities_to_create` suggestion. **The durable configuration lives in the folder context** (`entity_sources` / `entity_p31`, keyed by name) and is merged into the generated block at every `run` — never fill `source_url` directly in pubdom.json, it would be lost at the next regeneration:

```json
// pd_data/context.json
"entity_sources": {"Grafiche Baroni - Milano": "https://…"},
"entity_p31": {"Grafiche Baroni - Milano": "Q19652"}
```

Then ONE command creates everything ready: `create-entity <folder> --live` creates every entity whose source is present, writes the new QIDs into wd_cache.json and **automatically re-runs the pipeline**, so the statements flip to `ok` in the same execution.
Entities without a source stay `[SALTATO]`; unvalidated p31_qids are refused.
Suggested block shape (generated):

```json
{
  "name": "Grafiche Baroni - Milano",
  "role": "editore",
  "source_url": "https://…",  // merged from context.entity_sources — required, no source = never created
  "p31_qid": null,  // optional "instance of" class QID — validated against wikidata_entities.json when present
  "suggested": {
    "label": "Grafiche Baroni - Milano",
    "note": "La classe precisa (es. impresa tipografica) si sceglie al momento della creazione"
  },
  "action": "Crea l'item su wikidata.org (occorre una fonte), poi rilancia «resolve 'Grafiche Baroni - Milano' --live»: il QID va in cache e la dichiarazione diventa ok al prossimo run."
}
```

**For `ambiguous` names**: the entry includes a `candidates` array with the QID/label/description for the human's check.

**Review loop**: in "Cosa fare adesso", one line per entity to create (use the action text).

### create-entity command

Create Wikidata items directly from the CLI:

```bash
# Dry-run (default): prints the payload without creating anything
python3 -m pd_checker create-entity <folder>

# Live: actually creates items on Wikidata
python3 -m pd_checker create-entity <folder> --live
```

**Workflow**:
1. Review entities_to_create on the dashboard (default-creation disclosure shows what will be created)
2. Fill `source_url` for each entity (required — without it, the entity is skipped)
3. Optionally fill `p31_qid` with a validated class QID from `wikidata_entities.json`
4. Run `create-entity` in dry-run mode to verify the payload
5. Run `create-entity --live` to create the items
6. QIDs are written to `wd_cache.json` as result "ok" → next `run` makes the statement ok

**Hard rules**:
- **Never create without a source**: entities WITHOUT `source_url` are NEVER created (printed as `[SALTATO]`)
- **Never emit an unvalidated QID**: `p31_qid` MUST be in `wikidata_entities.json`; unknown QIDs are refused

**Exit codes**:
- Dry-run: 0 (1 if folder has no entities_to_create)
- Live: 0 if ≥1 created, 1 if all refused or credentials missing

---

## Review loop (dashboard → agent)

The dashboard is the human's review surface.
Every "Cosa fare adesso" action maps to something the agent can execute — when the human raises it, answer with the matching action, never by hand-editing verdicts:

- "Nuovo materiale o file rimpiazzati" — when a folder's disk content changes between rounds, facts.json is stale for every changed file: re-extract those scans with a fresh vision read and rebuild those items from scratch.
  Never reuse a facts entry because the filename matches: compare the on-disk file set (and sizes) against the claimed `images` — a same-name file of a different size is a DIFFERENT object, and old facts on it are mixed data, not history (owner correction: old descriptions ended up on replacement scans).
  A duplicate PUBLISHED FRONT is one item too many: when the same printed photograph
  survives on several physical copies, keep ONE exemplar per view type (owner ruling: «una per tipo»), decided by comparing the fronts visually, keeping
  the sharpest/best-dated copy, and dropping the rest from facts before the run.
  Every facts item carries a `visible_text` transcription (at minimum '[nessun testo]'):
  the Commons description and the text-match P180 derive from it, and a package
  built without transcriptions is a defect, not a shortcut.
- "Conferma la data" — re-inspect the scan, correct `reference_year` / `year_source` in `pd_data/facts.json`, re-run.
  A year WRITTEN on the item is THE date — printed, postmarked, or handwritten on the document (`year_source`: `visible_text` / `postmark` / `manuscript`): it needs no confirmation and it decides boundaries.
  Only non-documentary sources (`visual_estimate`, `folder_context`, missing) require the owner's confirmation before the year counts.
  When NO written date exists anywhere on the item, the extraction may
  derive a period estimate instead of leaving the year empty:
  era-clues (clothing, vehicles, ship profiles, print and paper style) or
  historical termini (an issuer's active span) - always a range, not a point.
  Encode it as `reference_year` = best estimate with `year_source` null
  (a deduction, never `visual_estimate` evidence), and `date_evidence` naming
  the clues and the plausible band; the engine emits P571 with the circa
  qualifier and a to-review status, and the owner can override with the known
  year. Precedents: ANPIL safety cards (circa 1932, ENPI merger terminus),
  Paestum travel album (circa 1948, clothing and warship profiles).
- "resolve «nome» --live" — run `python3 -m pd_checker resolve "<name>" --live`.
  A found QID is cached and the next `run` turns the statement `ok`.
  Not found (exit 1) means the item does not exist on Wikidata: leave the statement QID-less (the name stays in the wikitext) or the human creates the item with a source and re-resolves.
  Before declaring not-found, try the it.wikipedia sitelink: search the Italian
  Wikipedia for the subject's title (list=search, then the page's pageprops
  wikibase_item) — labels vary («Fonte Colombo» is spaced, «Palazzo Vescovile»
  vs «palazzo papale») and wbsearch misses pages the article title reveals
  (owner lesson).
  A found entry is NOT yet the right entity: the exact-match guard accepts any
  homonym whose label coincides — surnames («Frumento» → a cognome page),
  same-named towns («Montecchio» → the Veneto comune), wrong institutional
  forms («cattedre ambulanti» vs «cattedra provinciale»). VERIFY the identity
  (labels AND description) before use; a wrong entry must be REMOVED from
  the cache (never left to fire the text-match).
  Ambiguous (exit 2) means the top Wikidata hits do not coincide with the name: the candidates are printed for the human to confirm — never auto-cache a weak match; cache the human-confirmed QID with `resolve "<name>" --confirm <QID>` (the only sanctioned write after review, fetches labels live).
- "Copertura entità" — after every extraction or dashboard review, diff the transcription's named entities (places, churches, institutions, military units, subjects of the depicted work) against the emitted statements: EVERY named subject must be either depicted (a P180 with a verified QID) or explicitly escalated (resolved `not_found` / `ambiguous`).
  An entity mentioned in `visible_text` that silently produces no statement is a review defect.
  Mentions on the address or message side are NOT subjects: the recipient's city, street or province on a mailed back must never become an SDC `depicts` claim — declare those strings in facts `depicts_exclude` and the text-match will skip them for that item.
  The text-match is SUBSTRING-based: a street name made of a city name
  («Via Roma»
  carries «Roma») fires the city unless excluded — add every such embedded city
  to `depicts_exclude` (owner correction).
  A creator's NAME printed in the caption (the credit line) is the P170 author, never
  a P180 subject: exclude the cached creator label from depicting on those items
  (Canova lesson, owner correction: «non raffigura Canova").
  `depicts` carries CONFIRMED subjects only (owner- or source-identified), never
  settings inferred from the scenery: an unconfirmed place stays prose in the
  description («in esterni tra fogliame»), out of the statements
  (owner correction: «dici giardini vaticani ma non posso confermarlo
  quindi togli» — the visual guess of Vatican Gardens was removed and the photos
  re-titled without the location).
  Labels on Wikidata rarely match prints letter-by-letter (`S. Domenico`, `94° FANTERIA`, abbreviations): resolve the real item, then add the exact printed form as a cache alias pruned to context (verify the label live before caching; wrong-entity false matches are real — e.g. a church in another city mistaken for the intended subject).
  The author credited on the item is P170 (creator), never `depicts`: write the full authoritative author name in facts and never alias a printed author form in the cache — it would fire the text-match and depict the author instead of the work (owner correction, Despujols card).
  Subjects identified IN THE IMAGE but not printed in the text (a photographed building with no caption) are declared per item in facts `depicts` as {label, qid} pairs — the label must be cache-verified; in regeneration it comes before the folder-level context.depicts and dedupes with it by QID.
- "Categorie per contenuto" — after the entity pass, propose Commons categories from the DEPICTED SUBJECT of each item, never from the archive's location: the dedicated regiment category for a military group photo («Category:94º Reggimento fanteria "Messina"»), the city of depicted subject and its painter/church/saint categories for a postcard reproduction, the issuing institution's categories for documents.
  Method: Commons search in namespace 14 using the subjects' names from the transcription and the resolved entities; prefer DEDICATED subject categories over generic ones («Category:Siena» is fine as support, but a dedicated subject category must lead when it exists).
  NEVER assign a category without verifying it exists: check every title live, then record it in cat_cache with the check date.
  Declare the result per item in facts `commons_categories` — the engine uses it INSTEAD of the folder context; context `categories` are only the fallback for items without their own declaration («Postcards of Italy» is still auto-added for Italian postcards).
- "Dichiara il paese" — add `country_of_origin` to `pd_data/context.json`, re-run.
- "Il proprietario li dichiara PD" — record the declaration per item in facts (`owner_verdict`, template + basis with date), re-run: the engine applies it as a `public_domain` verdict with full provenance.
  The review surface keeps showing what the declaration is — and what it is not: a date confirmation remains open, and PD-1996 is not attached without a provable publication year.
- Non-copyright blockers (Art.
  93 correspondence, portrait rights, privacy) — human decision only.
  Never override, never upload past a blocker under `strict`.
  The human CAN decide to proceed: on the owner's explicit consent (as heir, «tutti pronti» / «è tutto ok») re-run with `--upload-policy pd-only` (privacy cleared, low confidence still blocks) or `all` (everything ready, caveats stay in the reasons) — the blockers remain visible on the dashboard either way.
- "Pronto al caricamento" — propose `push` (dry-run is the default); `--live` only on the owner's explicit go.

Rule: the human decides, the agent executes; the agent never resolves a legal doubt by itself.

## End-to-end: analyze → review → upload

One owner message like «analizza <cartella> e, siccome mi va tutto bene, caricala» CAN drive the whole chain — but only through this exact order, with the three hard gates on the way (never skip, never force):

1. Extract (vision) → `run` the pipeline → regenerate dashboard.
2. Ask the owner for the folder context if missing (never invent provenance, holder, country, period).
3. Walk the review loop: unresolved names → `resolve --live`; missing entities → `entities_to_create` (created only with `source_url`, via `create-entity --live`, which also auto-reruns the package); blockers → owner decides.
4. `preflight` the package: every BLOCKED reason must be either fixed (context, sources, categories) or explicitly accepted by the owner — the Commons acceptance gate (licence + source + ≥1 category) refuses items under EVERY policy and is never bypassed.
5. `push <folder>` (dry-run): show the owner the plan — names, wikitext, flags — and the upload policy in force.
6. Only on the owner's explicit go (their message counts if it clearly says "upload"/«carica»): `push --live` with the prefix from context; report per-file results.
   Credentials must already be in the environment (PD_WM_*); if missing, stop and point to the README procedure — the agent never asks for secrets in chat and never creates credentials itself.
7. The owner can compress steps 3–6 into one confirmation («carica tutto»): that waives their item-by-item review — set `--upload-policy` accordingly (their responsibility; the reasons stay written on the items) — but the acceptance gate and the credentials rule still stand.

## Push to Wikimedia Commons

**Upload items with `upload.flag='ready'` to Wikimedia Commons.
Each item uploads ALL its images (front + back sides): retro sides get the ` (retro)` suffix, sets number with ` - <n>`, single items carry no index, and the annata (operative reference year) is appended by the shared `derive_filename`.
Retro pages are minimal {{Information}} pages linking back to the front.**

```bash
# Dry-run (default): shows what would be uploaded, NO network calls
python3 -m pd_checker push <folder> [--filename-prefix PREFIX]

# Live upload: actual upload to Commons (requires credentials)
python3 -m pd_checker push <folder> --live [--filename-prefix PREFIX]
```

After every ready item's upload (and for our files already on Commons), push attaches the package's structured data (SDC) to the corresponding file: missing claims only, never duplicated, never touching existing claims.
Only (cache-verified QIDs and complete dates qualify; a “circa” qualifier follows the date when the statement carries one.) In dry-run it prints the per-item claim count.
  P407 (lingua del testo) is emitted from `visible_text_lang` and P170 (creator)
  from the facts author with its death year; P31 follows the document type
  (Q192425 postcard, Q125191 photo).
Items whose local file is absent are skipped entirely — no upload, no SDC.

**Dry-run is the default** — without `--live` it prints the plan per item:
- Derived Commons filename
- Wikitext that would be used
- Upload comment
- Makes ZERO network calls, needs NO credentials

**Filename prefix resolution order:**
1. **Explicit `--filename-prefix` flag** (highest priority)
2. **Context `upload_prefix`** key (if set in context.json or pubdom.json context)
3. **Sanitized folder name** (fallback)

The prefix is sanitized (removes path separators and dangerous characters, keeps spaces).
When a default is auto-derived, the command prints which source was used.

**Tracking**: every uploaded wikitext carries `[[Category:Uploaded with pd-checker]]` — the hidden tool-tracking category (established Commons practice; MediaWiki creates the category page on first use).
Override with `--tracking-category <name>`, disable with `--no-tracking`.
`preflight` exempts this category from the unknown-category BLOCKED check because the page is tool-seeded, unlike user categories which must pre-exist in `cat_cache.json`.

**Live upload requires:**
1. **Explicit `--filename-prefix`** — never upload files with meaningless names
2. **Credentials via environment variables ONLY** (never argv, never files, never printed):
   - `PD_WM_OAUTH_TOKEN` — OAuth 2 owner-only bearer token (preferred).
     Registered at https://meta.wikimedia.org/wiki/Special:OAuthConsumerRegistration/propose/oauth2 (check "This consumer is for use only by <user>"; the access token is shown on the confirmation page — Wikimedia OAuth is centralised on meta, NOT Commons)
   - `PD_WM_BOT_USER` + `PD_WM_BOT_PASSWORD` — bot-password login flow.
     Created at https://commons.wikimedia.org/wiki/Special:BotPasswords (choose the upload/edit grants; the login name becomes `<account>@<suffix>`)
   - `PD_WM_CONTACT` — contact info for User-Agent (required by Wikimedia API etiquette)

**Upload behavior:**
- Only items with `upload.flag == "ready"` are uploaded
- Sequential uploads (one image at a time)
- Honors HTTP 429 + `Retry-After` headers
- **NEVER overwrites existing files** — if response has `upload.warning` of type `exists`/`exists-normalized`/`duplicate`, the item is marked failed and the upload continues with the next item
- Never passes `ignorewarnings=true` to the API

**Security:**
- Credentials only from environment variables

**Worked example** (real output on `Cardinale-Del-Val`, run with `--upload-policy all` so items are `ready`):

```text
$ python3 -m pd_checker push Cardinale-Del-Val

== Push: Cardinale-Del-Val ==
Items pronti: 8
Modalità: DRY-RUN
Prefix: Cardinale-Del-Val

[DRY-RUN] Cardinale-Del-Val - 1.png
  File: /media/.../Cardinale-Del-Val/1_fronte.png
  Wikitext:
    {{Information
     |description=(FRONT, printed): A / LONDRA / 10 ottobre / 1865 ...
     |date=1932
     |source=non specificato (imprint: Stab. Sansaini - Roma)
     |author={{unknown|author}}
     |permission=
    }}
 ...
```
With zero ready items (strict policy) the command refuses and exits 1:

```text
$ python3 -m pd_checker push Cardinale-Del-Val
[push] 0 pronti su 8; usa --upload-policy per cambiare la politica.
```
And the real send:

```bash
export PD_WM_OAUTH_TOKEN=...            # or PD_WM_BOT_USER + PD_WM_BOT_PASSWORD
export PD_WM_CONTACT="you@example.org"
python3 -m pd_checker push Cardinale-Del-Val --live --filename-prefix "Merry del Val santino"
```
- Never logged or printed
- Multipart form data built with stdlib (no shell strings)
- ONE urllib opener with cookiejar for the whole session (login + csrf + upload share cookies)

**Output:**
- Per-item status: OK / WARNING (exists, not overwritten) / FAILED / SKIP
- Summary with counts
- Exit code 1 if any failures or warnings in live mode

**Country code mapping**:
- `IT` → "PD Italy license tags" (matches ALL templates with this category, e.g., PD-Italy, PD-Italy-EdictGov, PD-Italy-audio, PD-ItalyGov)
- `GB` → "PD UK license tags"
- `VA` → "PD Vatican license tags" (if none exist, shows generic fallbacks: PD-old-70, PD-anon-70-EU)
- `US` → "PD US license tags"
- `EU` → "PD European Union license tags"
- `--anonymous` also matches "PD-anon license tags"
- `--restrictions` lists templates in "Non-copyright restriction templates (flat list)"

**Empty country fallback**: If a country code has no specific templates (e.g., VA for Vatican), the command prints a clear message and lists generic fallbacks (PD-old-70 for old works, PD-anon-70-EU for anonymous/EU works) instead of "Candidates (0)".

## OCR transcription (regolo mistral-small-4-119b, tiled)

Transcriptions are COMPLETE, never summaries (owner directive 2026-12-02): every visible line must appear in the output. The `ocr` subcommand calls an OpenAI-compatible chat endpoint with the image inline:

```bash
# Transcribe every scan claimed by facts.json (prints each transcription)
python3 -m pd_checker ocr Varie

# Only specific sides
python3 -m pd_checker ocr Varie --file 2_fronte.png --file 2_retro.png

# Write the transcriptions back into the package
python3 -m pd_checker ocr Varie --apply
```

Configuration is environment-only (same policy as the Wikimedia credentials):

- `PD_OCR_API_KEY` — required (falls back to `REGOLOAI_OPENCODE_API_KEY`)
- `PD_OCR_BASE_URL` — default `https://api.regolo.ai/v1`
- `PD_OCR_MODEL` — default `mistral-small-4-119b`

**Model choice matters** (live-tested 2026-12-02 on a dense 1930 Giornale d'Italia page): `mistral-small-4-119b` is the only regolo model that reads dense Italian newspaper pages reliably. `deepseek-ocr-2` hallucinates on them (mixed-language word salad, and empty output even on clean single-column crops), `gemma4-31b` loops on repeated phrases (×409 with the hardened prompt), and glm5.2/qwen3.5/gpt-oss are text-only. Multi-model transcription aggregation is therefore NOT possible on regolo today; `PD_OCR_BASE_URL` accepts any OpenAI-compatible endpoint if a second vision provider is ever wanted.

**Foreign-glyph strip**: the vision model splices CJK/cyrillic/arabic/thai/hangul/greek glyph runs into real text exactly where the print is unreadable (live-verified 2026-12-02: 195 runs across 17 of 29 sides, runs 1-21 chars). `_transcription` replaces each run with `[illegibile]` (ideographic spaces normalize to spaces) — alien glyphs never reach the facts, the dashboard, or Wikisource wikitext.

**Tiling**: pages over ~2.2 MP split into full-width vertical JPEG bands (48 px overlap) — a full-page request degrades transcription quality badly (invented masthead dates, word-salami tail), while ~2 MP bands keep it reliable. Small scans (postcards) stay whole: one tile, unchanged behavior. Band transcriptions join with a blank line; the duplicated overlap lines stay for the human proofread (pagequality level=1).

Two overrides (both live-verified 2026-12-02/03):
- `--fine-grid` — a 2-column × N-row grid (~0.9 MP per tile, 40 px overlap, row-major): doubles the per-character resolution for degraded or ultra-dense pages. Use it to re-transcribe sides flagged by the contamination scan (the GdI 11-Nov-1925 masthead the bands misread as «BERRARA» reads «Palazzo Sciarra» on a dedicated crop; the marker-heavy re-run cut [illegibile] markers by 60%).
- `--pre-scale` — resizes an oversized page DOWN to the band budget first, so the whole page travels in ONE request. For large-print booklets (the 1926-42 books) this is reliable and cuts 7-band scans to 1 request each (~2450 → ~350 requests for a 350-page corpus). NEVER for dense newspaper pages: transcription needs the per-character resolution there, keep banding or fine-grid.

With `--apply`, each side's transcription lands in the owning item's `ocr_texts` map (keyed by the image path as recorded in the item's `images` list — folder-prefixed; lookups fall back to the basename; re-runs overwrite per file, idempotent).
Record the model in the run manifest for the dashboard's "Modelli e riferimenti" panel: if `run.json` was already filed into `pd_data/`, write it back at the folder root first — the pipeline re-reads that copy and files it again:

```json
{"role": "Trascrizione OCR", "provider": "regolo", "model": "mistral-small-4-119b"}
```

OCR transcriptions are REVIEW EVIDENCE, never legal facts: a year that only OCR surfaces is promoted by the human (`reference_year` + `date_evidence`), not by the engine. Machine OCR errors on small print (masthead years and issue numbers drift) are expected — the human proofread fixes them.

**Post-OCR verification (owner directive 2026-12-02: «dobbiamo essere sicuri che sia tutto referenziato correttamente inclusa la trascrizione»)**: machine transcriptions of dense pages can hallucinate — three failure patterns seen live on the Giornali corpus: (1) repetition loops (a phrase repeated dozens of times — La Tribuna p.4 «General Gabb» ×49, absent from the scan), (2) anachronistic inventions (modern company names in a 1930 paper — «Alstom Power», «software», «ELKAB»), (3) invented passages grown around a real seed (a small «Varie da Paderno» item amplified into a full «Paderno Franciacorta» sports section with fabricated names). After every `ocr --apply` batch: run the contamination scan (worst-trigram repetition count ≥8 + modern-word filter), then visually verify flagged sides against the scans (observer subagent, image diff against the transcription claims) before trusting the text. A P180 built on a hallucinated mention is invalid — re-transcribe the side, then re-run the pipeline; entity candidates found only in contaminated text are never resolved. Genuinely illegible headlines stay [illegibile] — the model must never guess a reading (the GdI 3-Dic-1930 «rivolta ebrea in Galilea» headline is too degraded to read; the cataloging-session reading stays marked uncertain).

**Masthead digits are the least trustworthy zone of any scan** (live-verified 2026-12-07 on the Corriere Laziale / Osservatore della Domenica round): the same printed date was read as 3/5 March, 10/11 March, 1950/1951/1961, Anno V/VII, N.28/36/48 across machine OCR and observers — the 2↔3, 0↔6, 4↔8 digit confusions are systematic in small masthead type. The fix is the digit-level tiebreak: a dedicated read of the date line DIGIT BY DIGIT with each digit's shape described (closed loops, straight strokes), plus internal-coherence checks that discriminate misreads — weekday-vs-date (5 March 1952 was a Wednesday, 3 March a Monday), Anno-vs-founded-year, and content-vs-date (a paper mentioning Latina cannot be 1930 — the city was founded in 1932). Two concordant digit-level reads beat any number of divergent whole-line reads; record the winning reading and the discarded ones in `date_evidence`.

**Auto-accept homonym traps (live-verified 2026-12-07, extends the QID confirmation discipline):** the exact-match guard accepts any item whose LABEL coincides — including non-subject homonyms: «Carlo Alberto» auto-accepted the male GIVEN NAME (Q54257066) over King Carlo Alberto (Q181261), «Fratelli Bandiera» a Rome PRIMARY SCHOOL (Q52822349) over the patriot brothers, «Tivoli» the Copenhagen amusement park over the Lazio comune (Q159605), «EUR» the euro currency over the Roman district (Q1368377). Before the next pipeline run after any batch of resolutions: read each auto-accepted entry's DESCRIPTION in the resolve output, and when a trap is found overwrite the cache entry (`resolve <name> --confirm <correct-QID>`, or delete the entry and split into unambiguous labels, e.g. Attilio + Emilio Bandiera separately) — a poisoned cache entry fires the wrong P180 on the text-match pass.

The Commons description prefers the front side's OCR transcription (full text); the dashboard shows the vision summary FIRST (open — the richest overview) and every side's OCR below it, both complete.

## Facts schema (input)

**Top-level shape (binding, learned 2026-12-07 the hard way):** the file is a BARE LIST of item objects — `[{...}, {...}]`. A `{"items": [...]}` wrapper silently half-works: the pipeline tolerates it, but `ocr` crashes (`'str' object has no attribute 'get'` — it iterates the top level) and `pdf` dies on the missing `file` key. Every item needs at least: `file` (the target Commons filename, e.g. `"L'Agricoltore Sabino, 30 ottobre 1962.jpg"`), `document_type`, `content_title`, `images` (folder-prefixed paths), `visible_text_lang`. Hand-authoring a facts.json? Start from an existing folder's file and keep the shape.

- `file` (str), `document_type` — the IT dispatcher accepts ONLY:
  photo, postcard,
  letter, newspaper, magazine, manuscript, book;
  any other value (print, holy_card, unknown…) falls into «Tipo di documento
  non riconosciuto» → missing-data request + low confidence + BLOCKED
  (Leo XIII lesson: a commemorative print must be typed photo
  with the technique stated in the description).
  `book` (added 2026-12-03 for the scanned-books folders): a named author with
  a death year follows the author term (Art. 25); anonymous or corporate
  books follow 70 years from first publication (Artt. 26/27). The GB assessor
  and the anonymous template suggestions treat `book` like a periodical.
- `content_title` (str|null): content-themed Commons filename stem authored by the extraction step — answers “what IS this file” (see “Naming Commons files”); unique within the package; edited in review like `reference_year`
- `ocr_texts` (object|null): per-side COMPLETE OCR transcriptions written by `ocr --apply`, keyed by image path (folder-prefixed, basename fallback); review evidence, never a source of legal facts
- `owner_verdict` (object|null): the archive owner's explicit public-domain declaration — `{"template": "{{PD-Italy}}", "basis": "dichiarazione del proprietario (YYYY-MM-DD): …"}`.
  The engine applies it as the decision: status `public_domain`, the chosen template, provenance written in reason and notes; the term is NOT computed, the «tipo di documento» missing-data entry is cleared; non-copyright blockers (Artt.
  93/96-97) stay.
  The human's word is the datum — the agent only records it, never drafts one itself.
- `country_of_origin` (`IT|GB|VA`, default `IT`)
- `author` (str|null), `author_nationality` (str|null), `author_death_year` (int|null)
- `author_role` (`photographer|illustrator|printer|publisher`|null): role of the person/firm named in `author`; absent means unknown
- `is_anonymous` (bool), `rights_holder` (`natural|company|public_body|publisher|holy_see`|null)
- `photo_classification` (`simple|artistic|unclear`), `reference_year` (int|null), `year_source` (str|null)
- `visible_text` (str), `visible_text_translation` (str), `visible_text_lang` (str|null): language code for visible_text (e.g., `it`, `en`), inferred if not provided
- `translation_lang` (str), `has_identifiable_people` (bool|null), `vlm_confidence` (`high|medium|low`)
- `date_evidence` (str|null): the exact snippet the year came from
- `postmark` (object|null): `{"city": str|null, "date_text": str|null, "year": int|null}` — a postal cancellation is strong dating evidence; capture it even when the year is illegible (city + day/month narrow the estimate)
- `publisher` (str|null): publisher imprint found in the document (e.g., "Stab.
  Sansaini - Roma"); used for country suggestion and anonymous contradiction detection
- `is_vatican_asset` (bool|null): true when the item is a Vatican asset (distinct from rights_holder == "holy_see")
- `set_id` (physical object: groups front/back), `part` (`front|back|single`), `series_id` (related items), `images` (all files for the item: front + back)
- `has_handwriting` (bool|null): true when the item has handwritten text (address, message, signature of the sender); used for Art.
  93 correspondence-consent trigger.
  Set true for any handwritten content on the item.

## Verdict schema (output)

`status` (`public_domain|not_public_domain|uncertain`), `confidence`, `reason`, `legal_basis`, `commons_templates`, `commons_templates_candidate` (nature-tailored licence suggestions for the human — present only on uncertain verdicts, never applied), `commons_categories`, `missing_data`, `pd_year`, `years_until_pd`, `human_review_required`, `blockers_non_copyright`, `notes`, `rule_table_version`, `country_of_origin`, `shorter_term_applied`, `jurisdictions` (`{origin: {...}, italy: {...}}`), `extracted_facts`.

## Wikidata statement shape

Each statement in `wikidata.statements` has:
- `property` (e.g., "P571", "P170")
- `label` (Italian label, e.g., "data di creazione", "autore")
- `value` (human-readable string)
- `time` (ISO time string for date properties, e.g., `+1955-00-00T00:00:00Z` for year precision)
- `precision` (integer: 9 for year precision)
- `qid` (Wikidata QID when resolved, else null)
- `source` (field path in verdict/context)
- `status` (`ok` | `da_rivedere`)
- `qualifiers` (optional list of `{property, label, qid}` for qualifiers)

### Provenance rule: cache-first QID resolution

**Every emitted QID must be traceable to a verified cache entry.** The metadata step may ONLY emit a QID that exists in `wd_cache.json` — otherwise it emits no QID and marks the statement `da_rivedere`.

**Commands:**

**Resolve a name to QID** (cache-first; `--live` adds a guarded Wikidata search — exact match auto-caches, non-coinciding top hits are stored as `ambiguous` with the candidates for the human, nothing found stores `not_found`):
```bash
python3 -m pd_checker resolve "Rafael Merry del Val"
# Prints: Q507540

python3 -m pd_checker resolve "Grafiche Baroni - Milano" --live
# Ambiguous → prints the top candidates, exit 2: the human confirms the right QID
```

**Note**: Cache search/list functionality is available through the `catalogs` module as library calls (no standalone CLI).

**Cache shape** (`wd_cache.json`):
```json
{
  "note": "Name -> Wikidata QID lookups",
  "fetched": "YYYY-MM-DD",
  "names": {
    "<name>": {
      "qid": "Q…" | null,
      "label_it": str,
      "label_en": str,
      "result": "ok" | "not_found",
      "checked": "YYYY-MM-DD"
    }
  }
}
```

**Resolution rules:**
- `lookup(name)` → OFFLINE, cache-only (no network, no side effects)
- `resolve(name, live=False)` → cache-first; if absent returns None WITHOUT creating an entry
- `resolve(name, live=True)` → cache-first; if absent calls Wikidata API `wbsearchentities` with proper User-Agent, stores result, returns QID or None
- **Network failure is not a verdict**: HTTP 429 / connection errors return a clean `error` state (exit 1, «API sovraccarica, riprova») and are NEVER cached as `not_found` — a rate limit says nothing about the item
- **Ambiguous → `--confirm`**: after the human reviews the printed candidates, `resolve "<name>" --confirm <QID>` is the ONLY sanctioned cache write — it fetches it/en labels live and refuses invalid or nonexistent QIDs

**P180 "raffigura" mining**: on every `run`, cached names appearing in an item's `visible_text` automatically become P180 depicts statements (the theatre, the issuer, the composers…).
Ordinary words are stoplisted (`circa`).
This is what makes the verification pass pay off: curate the people and places named in the transcriptions, `resolve "<name>" --live` each (pace the calls — Wikidata rate-limits), report found/absent with labels AND descriptions to the human (a bare-surname item described «cognome / family name» is NOT the person), `--confirm` the human-approved QIDs, then `run` — the statements flip to `ok`.
- **Never hand-write a QID** without a cache entry — the guard in `wikidata.py` drops any qid that is not in the cache and marks that statement `da_rivedere`.

### Extraction contract: `author_role`

The `author_role` field tells the tool how to interpret the `author` value.
The extracting agent must look at what the scans actually show:

- **`photographer`**: the signature/name appears **inside the artwork** (e.g., "A.
  Vasari fot.", a photographer's mark on the image itself).
  Emit P170 (creator).
- **`illustrator`**: the name appears as an **illustrator credit** separate from the photographic creation (e.g., "dis.
  X" on a printed card).
  Emit neither P170 nor P123; mark the item for review.
- **`printer`**: the name appears as a **printing works imprint** (e.g., "Stab.
  X", "Tipografia Y", "Arti Grafiche Z").
  Emit P123 (publisher) instead of P170; mark for review.
- **`publisher`**: the name appears as a **publisher's masthead** (e.g., "Edizioni X", publisher logo).
  Emit P123 (publisher) instead of P170; mark for review.
- **absent/null**: the role is unknown — use the current marker-based detection (look for "Stab.", "Tipografia", etc. in the author string).
  Backward compatible: no regression when the field is missing.

**Do NOT guess a role** when the visual evidence is ambiguous.
Absent = current behaviour, unchanged.

### Example: P571 with circa qualifier (estimate)

```json
{
  "property": "P571",
  "label": "data di creazione",
  "value": "1955",
  "time": "+1955-00-00T00:00:00Z",
  "precision": 9,
  "qid": null,
  "source": "extracted_facts.reference_year",
  "status": "da_rivedere",
  "qualifiers": [
    {
      "property": "P1480",
      "label": "circostanze della fonte",
      "qid": "Q5727902"
    }
  ]
}
```

When `year_source` is `visual_estimate`, `folder_context`, or the source is missing/not trusted (`visible_text`/`postmark`), the statement:
- sets `status` to `da_rivedere`
- adds a qualifier P1480 = Q5727902 (circa)
- includes `time` and `precision` fields

A folder-context year is not a confirmed date: it is backfilled from the folder period (a range uses its latest bound), so the claim sent to Wikidata carries the same uncertainty as an estimate.

Confirmed dates (source is `visible_text` or `postmark`) have no qualifiers and `status: ok`.

Overall `status` is `public_domain` only when the work is PD in its country of origin **and** in Italy.
Foreign works are capped by the Italian rule of the shorter term (Art.
188): they are protected in Italy no longer than at origin.

## Jurisdictions and terms (rule table `multi@2026-02`)

## Commons templates (real, verified templates)

### Licence templates

When a verdict is UNCERTAIN, no licence tag is emitted; the dashboard instead shows `commons_templates_candidate` — per-document-nature suggestions with the missing datum named (e.g. `{{PD-Italy}}` for a simple photo awaiting its production year).
Anonymous Italian printed works show BOTH `{{PD-Italy}}` and `{{PD-anon-70-EU}}` as alternatives — two framings of the same 70-year anonymous-term conclusion; the human picks at review.
Official documents of public bodies (military command, municipality, state: permit, letter, invitation) suggest the `{{PD-Italy-EdictGov}}` / `{{PD-ItalyGov}}` pair — Art.
5 L.633/1941 excludes official texts from copyright, but the "official act" nature stays a human confirmation.
A candidate is never applied by the tool.

| Case | Templates | Reason |
|------|-----------|--------|
| Italian simple photo, PD, author known/irrelevant | `{{PD-Italy}}` | PD-Italy for Italian photos; `{{PD-1996}}` per the per-class URAA condition below |
| Italian simple photo, PD, anonymous/pseudonymous | `{{PD-Italy}}` | Connected right, not author's right — the anon-EU tag does not apply to simple photographs; `{{PD-1996}}` per the per-class URAA condition below |
| Artistic photo, PD, author death >70y ago | `{{PD-old-70}}` | PD-old-70 for life+70; `{{PD-1996}}` per the per-class URAA condition below |
| Anonymous artistic/pseudonymous work, PD | `{{PD-anon-70-EU}}` | EU anonymous works; `{{PD-1996}}` per the per-class URAA condition below |
| Not in PD / uncertain | `[]` | No templates |

**URAA condition for {{PD-1996}} (per-class, live rule)**: the template attaches only when the work was ALREADY in the public domain in its source country on 1996-01-01 — judged with the term in force then, per class:

| Class | Term in force on 1996-01-01 | {{PD-1996}} eligible when |
|-------|------------------------------|---------------------------|
| Simple photograph (IT Art. 92 pre-reform) | 20 years from production | production year + 20 ≤ 1996 (production ≤ 1976) |
| Anonymous/pseudonymous work (IT Art. 27 pre-reform) | 50 years from first publication | publication year + 50 ≤ 1996 (publication ≤ 1946) |
| GB photograph, unknown author, taken before 1957-06-01 | 1956 Act 50y from first publication + 1995 revival (reg. 16(d)) | eligible only when taken ≤ 1925 |
| Named author | life + 50 (pre-reform) | author death year + 50 ≤ 1996 |
| Named author, death year unknown | not provable | never eligible — no tag |

When the work is NOT eligible:
- `{{PD-1996}}` is NOT attached
- The verdict includes `us_status: {"restored_until": <publication year> + 96, "basis": "URAA"}` — the US term runs 95 years from publication, so the work enters the US public domain on January 1 of (publication + 96); a work already home-PD at the URAA date never gets a restoration
- The upload flag is blocked with an Italian note explaining the US restoration
- The copyright verdict itself remains correct (PD in country of origin is still TRUE)

### Legal reference links (verified 2026-12-10)

Canonical sources for the rules above — link these when explaining a verdict or writing project documentation; never paraphrase the law from memory:

- **URAA** (the {{PD-1996}} condition — US copyright restoration of foreign works still protected at home on 1996-01-01): https://en.wikipedia.org/wiki/Uruguay_Round_Agreements_Act (Italian: https://it.wikipedia.org/wiki/Uruguay_Round_Agreements_Act) · Commons policy page, Italian version: https://commons.wikimedia.org/wiki/Commons:URAA-restored_copyrights/it
- **DDL Amorese** (C. 2224, XIX legislatura, presented 2025-02-04: would extend simple-photo protection from 20 to 70 years from production — STILL A BILL, not law: the engine keeps applying the 20-year Art. 92 term until it is enacted): official status https://www.camera.it/leg19/126?idDocumento=2224&leg=19 · Wikimedia Italia's opposition https://www.wikimedia.it/news/wikimedia-italia-contro-lestensione-del-diritto-dautore-per-le-fotografie-semplici/
- **UK pre-1957 photographs** (the 50-years-from-first-publication rule — 1956 Act s.3(4)(b), preserved by CDPA 1988 Sch.1 para 12(2)(c)): https://commons.wikimedia.org/wiki/Commons:Copyright_rules_by_territory/United_Kingdom · https://en.wikipedia.org/wiki/Copyright_Act_1956
- **L. 633/1941** (consolidated text — Artt. 25/26/27, 87, 92): https://www.normattiva.it/eli/id/1941/07/16/041U0633/CONSOLIDATED

**Note**: `{{PD-Italy-photo}}` does NOT exist (404).
Use `{{PD-Italy}}` for Italian simple photographs.

### Source template

`{{Self-scanned}}` — REQUIRED for every self-made scan.
This template indicates that the uploader created the digital reproduction themselves.

**Important**: `{{Self-scanned}}` is used when the uploader scanned a work they did not create.
It is NOT used when:
- The work was downloaded from elsewhere (use `{{Own scan}}` only for truly self-made scans)
- The scan was made by someone else

### Caveat templates

| Case | Template | Reason |
|------|----------|--------|
| Identifiable people in PD work | `{{Personality rights}}` | Recommended (not required) when identifiable people appear — including in old PD works. Warns about portrait/personality rights under Art. 96-97. |

### {{Information}} block (REQUIRED by Commons)

Every Commons upload requires an `{{Information}}` template with these fields:

- `description` — Italian description from visible text/subject
- `date` — Reference year or "n/d" if unknown
- `source` — `{{Self-scanned}}` for self-made scans
- `author` — Author name or "sconosciuto" if unknown
- `permission` — Empty string (no specific permission needed for PD works)

### Why {{PD-Art}} and {{PD-scan}} are NOT used

**{{PD-Art}}** is "only for use when the initial reproduction was by means of a photograph, rather than a scan".
For a self-made scan of a flat 2D public-domain work, this template is inappropriate.

**{{PD-scan}}** "must not be used when you yourself personally made the scan".
This template is for scans made by others, not for self-made scans.

**Correct approach**: A self-made scan of a flat 2D public-domain work needs only:
1. The source-country PD tag (e.g., `{{PD-Italy}}`, `{{PD-1996}}`)
2. `{{Self-scanned}}` as the source template
3. No {{PD-Art}} or {{PD-scan}} — explicitly do NOT use these

### {{PD-Italy}} simple-vs-artistic caveat

Italy has two different terms for photographs:
- **Simple photographs** (`foto semplice`): 70 years from production (Art.
  92, L.
  182/2025)
- **Artistic photographs** (`foto d'arte`): life + 70 years (Artt.
  2+25)

The engine distinguishes these via `photo_classification` (`simple|artistic|unclear`).
For simple photos, `{{PD-Italy}}` is correct.
For artistic photos, use `{{PD-old-70}}` instead.

## Template catalog validation

The checker validates every Commons template using two complementary methods:

| Check | Command | Network | Authority | Use case |
|-------|---------|---------|-----------|----------|
| **Offline snapshot** | `validate <folder>` | No | Snapshot membership (fast, may age) | Pipeline default, CI |
| **Live API query** | `verify-live <folder>` | Yes | Authoritative (page exists/missing/redirect) | Occasional confirmation |

### Offline snapshot check (`--check`)

Validates templates against a downloaded catalog (`commons_templates.json`) from Wikimedia Commons Category:Primary license tags.

**Update the catalog** (requires network):
```bash
python3 -m pd_checker update
```
Downloads the latest template list from Commons and rewrites `commons_templates.json`.

**Check verdicts for unknown templates** (offline): Runs automatically during `python3 -m pd_checker run <folder>` or explicitly via:
```bash
python3 -m pd_checker validate <folder>
```
Prints one line per unknown template with the file that carries it.
Exit 1 if any unknown, 0 if clean.

### Live API verification

Queries the MediaWiki API directly (`action=query&titles=Template:X&redirects=1`) to verify each template exists on Commons.
This is the authoritative check: it handles redirects and detects missing templates even if they were in the snapshot.

**Verify templates live**:
```bash
python3 -m pd_checker verify-live <folder>
```
Prints one line per template: `Name -> exists` / `Name -> missing` / `Name -> redirect to Y`.
Exit 1 if any template is missing, 0 otherwise.

### Test coverage

Run `python3 -m pytest pd_checker/tests/test_templates.py -q` to validate that EVERY template the engine emits is present in the catalog.
This test fails if someone reintroduces a phantom template.

| Country | Case | Term | Counted from |
|---------|------|------|--------------|
| IT | Simple photograph | 70 years (Art. 92, L. 182/2025) | production |
| IT | Artistic photograph / work | life + 70 (Artt. 2+25) | author's death |
| IT | Anonymous / collective | 70 years (Artt. 26/27) | first publication |
| IT | Public body | 20 years (Art. 29) | first publication |
| IT | Letter | Art. 93 consent, **no term** | — |
| GB | Photograph (any holder) | life + 70 (CDPA s.12) | author's death |
| GB | Unknown author | 70 years (CDPA s.12(3)) | making |
| GB | Pre-1 Jun 1957 | 50 years (CDPA Sch.1) unless extended/revived → uncertain | creation |
| VA | Vatican-asset / Holy See work | 70 years (L. CXCVII/2017 Artt. 4-5) | fixation / first publication |
| VA | Anything else | Italian law applies suppletively (Art. 1) | — |

**Corporate ownership does not by itself change the term.** In both Italy and the UK the term follows the natural author's life (life + 70) even when a company holds the rights.
It moves to "from publication" only when the *work* is anonymous (Art.
27), a collective work (Art.
26), or a public body's (Art.
29).

## Hard rules

- **Public domain ≠ publishable.** Always surface the non-copyright blockers: portrait / personality rights (Artt.
  96-97), correspondence consent (Art.
  93), privacy.
  A corporate holder can never waive the author's moral rights (Art.
  20).
- **Only a year read from the item itself may decide a boundary.** Printed text and postmark years decide; visual estimates and folder-context backfills are inferences — when the resulting expiry falls within the estimate margin (±10 years) of the current year, the verdict MUST be `uncertain`.
  A period range backfills with its latest bound.
- **The margin weighs the operative term.** The ±10-year guard evaluates the expiry of the term the branch actually applies, not a discarded one: for Italian simple photographs produced ≤2004 that is the 20-year no-revival term (production + 20); for ≥2005 it is the 70-year term.
  At current dates only the 20-year side can land inside the window (production 1996–2004).
- **No evidence, no verdict.** An item with no textual evidence and a low-confidence extraction must not receive a `public_domain` verdict: the classification and the year would both be guesses.
- The dashboard is triage + evidence, never a green light.
- Version the rule table.
  If a law changes, bump `RULE_TABLE_VERSION` and the affected jurisdiction table.

## Upload policies

The `--upload-policy` flag controls when an item is marked as *Pronto* (ready for upload):

| Policy | When an item is "Pronto" | Use case |
|--------|--------------------------|----------|
| `strict` (default) | Public domain AND no non-copyright blockers AND no missing data | Conservative approach: only items with no known issues |
| `pd-only` | Public domain with high/medium confidence (non-copyright blockers ignored) | Copyright-only assessment; human reviews other issues |
| `all` | **Every item is marked ready**, including uncertain ones | User override: proceed despite tool's caution |

### Important: `all` policy is an informed-consent override

When using `all` policy:
- **Every item gets `upload.flag = "ready"`** — even uncertain items with no licence templates
- **The reason string keeps all caveats** — never hides blockers or uncertainty
  - For items with blockers: `Politica 'all': caricamento voluto dall'utente; rimangono i blocchi: <...>`
  - For uncertain items: `Politica 'all': caricamento voluto dall'utente; verdetto incerto: <original reason>`
- **Licence templates remain unchanged** — uncertain items still get NO PD licence tags
  - The invariant: the tool states the facts; the human chooses to proceed
  - This is NOT a dark pattern: the reason strings are the user's informed-consent surface

### Commons acceptance is a per-file fact, not a policy choice

Under every policy, push refuses items that fail the Commons checklist — Commons acceptance is a per-file fact, not a policy choice.
The checklist has three requirements:

1. **Licence tag present** — an item whose page would carry no licence tag is refused with `[RIFIUTATO] <file>: nessun tag di licenza — Commons avvierà la cancellazione`
2. **Source declared** — an item with `information.source` empty or in {"", "non specificato", "da confermare", "n/d"} is refused with `[RIFIUTATO] <file>: fonte non dichiarata — Commons segnala i file senza fonte`
3. **At least one category** — an item with no `commons_categories` is refused with `[RIFIUTATO] <file>: nessuna categoria — Commons segnala i file non categorizzati`

Refused items are never planned in dry-run and never uploaded in live.
If all items are refused, the command exits with code 1.
This design ensures that the bot cannot cause Commons deletions for any user.

This design ensures that when a user overrides the tool's caution, the audit trail remains honest about what the tool actually knows vs. what the human decided to do anyway.

## Verification

`python3 -m pytest pd_checker/tests -q` — the rule tables, the evidence guards, the upload policies, the catalogue guards and the dashboard structure are covered by tests.

## Newspaper and periodical flow

A complete issue is ONE item: `file` = the front page scan, `images` = all
page scans in declared order, `content_title` = masthead + printed date
(e.g. "La Fiamma, 30 ottobre 1921").
The item is compiled into a single PDF with `pd_checker pdf <folder>`
(\`pd_data/pdf/<title>.pdf\`, img2pdf lossless) — Commons and the
it.wikisource Index want the PDF, not loose JPGs.
The Commons PDF filename is the BARE content title — no upload_prefix is
ever glued in the newspaper flow (owner directive 2026-12-02: the
filename carries only the newspaper reference); the Indice:/Pagina:
titles mirror it.
After the Commons upload (`pd_checker push <folder> --pdf` uploads
the compiled PDFs — same credentials flow, dry-run default, SDC
attaches to the PDF), `pd_checker wikisource <folder>` emits the
Indice: page wikitext per item (Proofreadpage_index_template, verified
live on it.wikisource ns 110) into `pd_data/wikisource/<title>.wiki`.

Two paths for getting the Index and Page: pages onto it.wikisource:
1. **Manual paste** — the owner copies the generated `.wiki` files into the Indice: and Pagina: namespace.
2. **`wikipost` subcommand** — `pd_checker wikipost <folder>` posts directly via MediaWiki API:
   - Dry-run by default; `--live` requires an owner-only OAuth token (`PD_WS_OAUTH_TOKEN`, falling back to the Commons `PD_WM_OAUTH_TOKEN` — one Wikimedia token per account, valid on it.wikisource if the consumer's grants include page creation).
   - Creates pages without overwriting (create-only guard).
   - Skips items whose PDF is not yet on Commons (an Index without its Commons file renders a browsable-but-empty image area).
   - Local `pd_data/wikisource/` files remain the manual fallback.

**The 2026-12-01 hCaptcha API policy and `--manual`**: the WMF now requires an hCaptcha token for API edits from sessions without the `skipcaptcha` right (phab T430520; the right is exempt for autoconfirmed users in BROWSER sessions, but OAuth sessions do not carry it — grant-filtering). A CLI cannot produce the token, so `wikipost --live` fails with `{'captcha': {'type': 'hcaptcha', 'error': 'missing-token'}}` on page creation. The sanctioned workaround is `pd_checker wikipost <folder> --manual`: it generates `pd_data/wikisource/manual_publish.html` — a local control page with one «1. Copia il testo» + «2. Apri su Wikisource» pair per pending page (the link opens the EMPTY it.wikisource edit form; the owner pastes into the big textbox and clicks «Pubblica pagina» — the browser session passes the invisible hCaptcha natively). Already-created pages are detected via the read-only existence check and marked ✓. Long-term fix: request the `confirmed` group on it.wikisource (it carries skipcaptcha) or run a bot-flagged account, then `--live` works again. Commons is NOT affected: file uploads and SDC attaches (wbeditentity) pass without captcha.

The two platforms host different things and both are used, in order:
scans to Commons (one PDF per work), then transcription to
it.wikisource (Indice: + Page: proofreading, linked to the PDF).
US copyright binds every Wikimedia upload regardless of origin
(servers in the USA): Commons and Wikisource both refuse a work that
is still under the URAA term even when the source-country term has
expired. A 1950s Italian newspaper is not uploadable until the
US term (publication + 95) expires, even though the Italian term is
spent.

**Entity coverage for newspaper issues** (owner directive 2026-12-02,
extending the «Copertura entità» review rule): every place, person or
object MENTIONED in an issue's texts — cities, buildings, monuments,
works, notable people — must be referenced in the item's metadata:
a `raffigura` (P180) statement with a cache-verified QID, or an explicit
escalation (`not_found` / `ambiguous`). Main cities also become Commons
categories where the category exists. Mentions without a Wikidata item
(local shops, private citizens) stay in the text — there is nothing to
link. Resolve each name with `resolve "<name>" --live` (paced —
Wikidata rate-limits), bring the ambiguous ones to the owner for
`--confirm`, then add the statements to the item's `wikidata.statements`;
the run-time P180 mining picks up cache-verified names automatically.

### Naming conventions for Indice: and Pagina: pages (live-verified 2026-12-01)

- **Indice: title** mirrors the Commons file name INCLUDING the `.pdf` extension — since the 2026-12-02 bare-title directive, no upload_prefix is glued:
  `Indice:La Tribuna, 18 novembre 1925.pdf`
  ↔ `File:La Tribuna, 18 novembre 1925.pdf`
- **Pagina: title** follows the pattern:
  `Pagina:<Commons file base incl. .pdf>/<N>` where N = 1..len(images).
- **`|NomePagina=`** = the Commons file base WITHOUT the `.pdf` extension
  (live: `Indice:X.pdf` has `NomePagina=X`).
- **`|Immagine=`** = NUMERIC page number of the cover (live samples: `Immagine=1`, `Immagine=5`), never a filename.
- **Page header `{{RigaIntestazione|<left>|<center>|<right>}}`**:
  live periodical usage puts the PAGE NUMBER in the left cell,
  the WORK TITLE in the center cell, right cell empty,
  plain text without italics:
  `{{RigaIntestazione|2|IL BUON CUORE|}}`.

## The printed masthead beats the folder and the inventory

The issue date and title printed on the scan are THE data.
Folder names and owner lists can be wrong (verified 2026-12-01:
"11-Set-1925" printed 11 November 1925; "3-Dic-1920" printed
3 December 1930; "Il-Tempo/4-Feb-1923" was Giornale d'Italia).
The vision extraction reports the printed dateline verbatim and the
facts use it; folder names are never copied into metadata.
Weekday consistency (e.g. "Mercoledì 11 ..." proves 11 Nov 1925,
not 11 Sep) is admissible evidence.

## Completeness audit via printed page numbers

When numbered pages are visible, the extraction reports the printed
sequence and the gaps: Umbria Verde, November 1924 carries pp. 161-176
with 166-171 missing — three spreads the folder does not contain.
The date evidence records which pages are present and which are
missing; a "complete issue" claim in an inventory is never trusted
without the printed sequence.
