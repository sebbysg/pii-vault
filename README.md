PII Vault does not catch every piece of personal data. It looks for common patterns and bundled name lists, so unusual names, nicknames, photos, handwriting, scanned pages without a text layer, text inside images, unusual identifier formats, and personal details written in ordinary prose can be missed. Always read the review list and the exported document before you share it or give it to an AI assistant.

# PII Vault

PII Vault is an offline pseudonymisation tool for `.docx`, `.pdf`, and `.txt` documents. It replaces personal data with consistent placeholders such as `[[PERSON_1]]` so you can share a document or give it to an AI assistant, then restore the original values afterwards from a local mapping file.

All processing stays on your machine. The tool makes no network calls, uses no cloud APIs, and sends no telemetry. Name lists and detection rules ship with the package and work offline after install.

## What it tries to detect

- Names, including common Singapore and international name patterns
- Email addresses
- Phone numbers, including Singapore `+65` and 8-digit numbers
- NRIC/FIN values that match the official format and checksum
- Street addresses, unit numbers, and Singapore postal codes
- Dates of birth when they are labelled
- Bank account numbers when they are labelled
- Other structured identifiers such as payment card numbers, IBANs, and labelled passport numbers

It also looks in places personal data often hides:

- Word headers, footers, comments, footnotes, endnotes, tracked changes, hyperlinks, and document metadata
- PDF page text, metadata, annotations, and form field values

## Limits and unhandled cases

Check these before you rely on an export:

- Detection is heuristic. False positives and missed items are both possible. Use the review step.
- Images, scanned PDFs, and handwriting are not read. There is no OCR.
- Embedded Word objects and PDF attachments are not scanned. PDF attachments are copied through unchanged, and the scan warns you when they are present.
- Password-protected PDFs are rejected.
- Unusual name orders, initials-only names, and names missing from the bundled lists may be missed unless you add them in review.
- Unlabelled dates, unlabelled account numbers, and free-text descriptions of a person can be missed.
- Word replacement keeps paragraphs, tables, headers, and comments, but text that was split across styled runs is written back into the first run of that paragraph.
- Some PDFs cannot be rewritten in place. In that case PII Vault writes a simplified text PDF and says so. Visual layout may change.
- The mapping file contains the original personal data. Anyone with that file can reverse the placeholders.

## Install on Windows

1. Install [Python 3.10 or later](https://www.python.org/downloads/) and tick **Add python.exe to PATH**.
2. Open this folder in Command Prompt or PowerShell.
3. Double-click `start.bat`, or run:

```bat
py -3 -m venv .venv
.venv\Scripts\activate
python -m pip install -e .
python -m pii_vault serve
```

The local page opens at [http://127.0.0.1:8765/](http://127.0.0.1:8765/). It listens only on this computer.

## Command line

```bat
pii-vault scan letter.docx
pii-vault export letter.docx --review letter.docx.review.json
pii-vault restore letter.pseudonymised.docx --map letter.pii-map.json
```

`scan` writes a review file. Set `"accepted": false` for a false positive, or add a missed value, then export. `--yes` accepts every detection without review and is meant for tests, not for documents you will share.

## Review, export, restore

1. Scan the document.
2. Accept or reject each detection. Add anything the scan missed.
3. Export. You get a pseudonymised document and a `.pii-map.json` mapping file.
4. Share only the pseudonymised document.
5. To restore, use the pseudonymised document and the mapping file together.

Keep the mapping file local. Do not send it to an AI assistant or attach it to the shared document.

## Tests

```bat
python -m pip install -e ".[dev]"
pytest -q
```

Tests use synthetic documents only.

## Licence and data

This repository is private. Do not commit real personal data. Sample files under `samples/` are synthetic.
