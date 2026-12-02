# pd_checker — internals del pacchetto

Pacchetto Python, file di catalogo e suite di test. La documentazione rivolta all'utente — incluso il dettaglio legale — è nella radice del repository ([`../README.md`](../README.md)).

## Cosa fa il pacchetto

Legge una cartella di materiale scannerizzato, applica in modo deterministico le regole di copyright per Italia, Regno Unito e Vaticano, e prepara i metadati Commons e Wikidata necessari a pubblicare ciò che passa.

Non chiama mai un modello per decidere la legge, e non inventa mai un identificativo, un template di licenza o una categoria.

## Moduli

Moduli principali (la libreria vive in `core/`); `python3 -m pd_checker` è l'unica superficie di comando.

- `__init__.py` — superficie del pacchetto. riesporta `evaluate`, `evaluate_many`, le tre costanti di stato e `RULE_TABLE_VERSION`.
- `__main__.py` — l'unica riga di comando (17 sottocomandi), l'orchestrazione del pipeline e il cancello di preflight.
- `core/rules.py` — il valutatore deterministico: termini per paese più orchestrazione del motore. La sua docstring cita ogni fonte legale, articolo per articolo.
- `core/catalogs.py` — i quattro cataloghi Wikimedia e la verifica live via API, dietro un'unica costante `DATA_DIR`.
- `core/context.py` — contesto della cartella (provenienza, detentore dei diritti, paese, periodo), il suggerimento del paese da segnali di lingua e luogo, e la correlazione tra serie.
- `core/wikidata.py` — costruisce le dichiarazioni Wikidata, la lista delle categorie e il manifest di caricamento a partire da verdetti e contesto.
- `core/report.py` — genera la dashboard HTML statica di revisione (interfaccia in italiano; unico script: il tasto ESC chiude l'ingrandimento delle immagini).
- `core/push.py` — l'invio a Commons via API: dry-run di default, credenziali solo da variabili d'ambiente, mai sovrascrive file esistenti.
- `core/ocr.py` — la trascrizione OCR dei lati via endpoint OpenAI-compatibile (default mistral-small-4-119b via regolo, tutto configurabile via ambiente); `ocr --apply` scrive `ocr_texts` nel pacchetto; le pagine grandi si dividono in bande (~2,2MP) e `--fine-grid` usa una griglia 2 colonne (~0,9MP/tile) per le pagine degradate; la pulizia automatica (script stranieri, markdown, confabulazioni con underscore) è incorporata.
- `core/newspdf.py` — il flusso quotidiani/periodici: compila le scansioni di un item in un unico PDF (`pd_data/pdf/`, img2pdf senza ricodifica) come lo vogliono Commons e l'Indice di it.wikisource.
- `core/wikisource.py` — genera localmente il wikitext della pagina Indice: di it.wikisource per item (Proofreadpage_index_template, ns 110) in `pd_data/wikisource/`; l'incollaggio su Wikisource è manuale.
- `core/wikipost.py` — invia le pagine Indice:/Pagina: a it.wikisource via API MediaWiki: dry-run predefinito, --live solo col via dell'archivista, crea senza sovrascrivere, salta gli item il cui PDF non è ancora su Commons. `--manual` genera la pagina locale di pubblicazione assistita (per la policy hCaptcha del 2026-12-01 che blocca le modifiche via API senza diritto skipcaptcha: copia+apri nel browser, l'umano passa il captcha invisibile).

## File di dati

- `data/commons_templates.json` — il catalogo Commons dei template di licenza scaricato: 1357 template con i loro metadati di categoria.
- `data/wikidata_entities.json` — le proprietà e gli elementi Wikidata che lo strumento può emettere, ciascuno verificato via API Wikidata.
- `data/wd_cache.json` — la cache nome→QID. È l'unica fonte dei QID. Un QID è l'identificativo numerico di un'entità Wikidata (es. `Q507540` è Rafael Merry del Val).
- `data/cat_cache.json` — le categorie Commons verificate finora.
- `SKILL.md` — come un agente pilota lo strumento: pipeline, controlli e comandi di convalida (in inglese, come tutta la documentazione per agenti).

I file di catalogo in `data/` sono dati di rilascio, non scratch: il pipeline e i test li trattano come sola lettura.

## Flusso dei dati

```mermaid
flowchart LR
    F[facts.json] --> R[rules]
    C[folder context] --> R
    R --> W[wikidata: statements]
    W --> X[context: correlation]
    X --> P[report: dashboard]
    P --> D[pubdom.json]
```

## Invarianti che il codice impone

- `rules.py` non chiama mai un modello. Fatti identici producono sempre lo stesso verdetto.
- Lo stato complessivo è `public_domain` solo se l'opera è di pubblico dominio nel suo paese d'origine **e** in Italia. Una valutazione `incerta` su un lato rende incerto lo stato complessivo.
- Solo un anno letto dall'elemento stesso (testo stampato, timbro postale) può decidere un confine. Qualsiasi altro anno è protetto dal margine.
- I blocchi non-copyright — diritti sul ritratto, consenso alla corrispondenza — sono indicati separatamente e non cambiano mai lo stato del copyright.
- Nessun template di licenza viene emesso mentre il verdetto è `incerto`.
- `wikidata.py` non emette mai un QID che non sia in `wd_cache.json`; un nome non risolto è marcato `da_rivedere`.
- Template, entità Wikidata e categorie sono convalidati su cataloghi reali. Uno mancante è segnalato sull'elemento, mai presupposto.

## Test

```bash
python3 -m pytest pd_checker/tests -q
```

La suite copre le tabelle regole, la logica delle giurisdizioni, il tetto del termine più breve, il ramo dei detentori aziendali, i margini sulle stime, la gestione del ruolo d'autore, le guardie sui cataloghi e la struttura della dashboard generata.
