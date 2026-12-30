PII Vault does not catch every piece of personal data. It looks for common patterns and bundled name lists, so unusual names, nicknames, photos, handwriting, scanned pages without a text layer, text inside images, unusual identifier formats, and personal details written in ordinary prose can be missed. Always read the review list and the exported document before you share it or give it to an AI assistant.

# PII Vault

PII Vault is an offline pseudonymisation tool for `.docx`, `.pdf`, and `.txt` documents. It replaces personal data with consistent placeholders such as `[[PERSON_1]]` so you can share a document or give it to an AI assistant. The default mode can restore the original values afterwards from a local mapping file. A permanent-mask mode uses the same markers but cannot be undone.

All processing stays on your machine. The tool makes no network calls, uses no cloud APIs, and sends no telemetry. Name lists and detection rules ship with the package and work offline after install.

## What it tries to detect

- Names, including common Singapore and international name patterns, names in full capitals, `s/o` and `binti` names, and Chinese names that stand alone or beside a title such as 先生
- Names shown by the words around them, whatever the name: a greeting, a sign-off, a role such as "his wife", an attendance list, a chat sender, or "My name is"
- Part of a name, such as "Vikram" after "Vikram Desai". It gets a numbered form of the same placeholder, unless two people share it
- Email addresses
- Phone numbers, including Singapore `+65` and 8-digit numbers
- NRIC/FIN values in the S, T, F, G, and M series, including ones with a mistyped check letter
- Whole Singapore addresses, from the block or house number to the postal code, and unit numbers and postal codes by themselves
- Dates of birth when they are labelled
- Bank account numbers when they are labelled
- Other structured identifiers such as payment card numbers, IBANs, and labelled passport numbers

It also looks in places personal data often hides:

- Word headers, footers, comments, footnotes, endnotes, tracked changes, hyperlinks, and document metadata
- Word reviewer identities in attributes such as `w:author` and `w:initials`, and in `word/people.xml`
- Word charts, diagrams, and picture descriptions
- PDF page text, metadata, annotations and the text drawn in them, annotation authors, link addresses, bookmarks, and form field values
- Embedded `.txt`, `.docx`, and `.pdf` attachments or Word objects, which are scanned and pseudonymised with the same placeholders

## Hidden identities and embedded files

Reviewer names stored only as XML attributes are shown in the review step and replaced with the same placeholders used in the document body. Reviewer initials get their own short placeholder, such as `[[I1]]`, and are replaced only where Word stores them. Restore puts those identities back.

Two things are left out of every export and are not restored: the small first-page picture that Word can keep in a file, and PDF comments that have a file attached.

Embedded files are handled as follows:

- If the embedded file is `.txt`, `.docx`, or `.pdf`, PII Vault scans it, shows detections in review, and writes a pseudonymised copy into the export.
- If the embedded file cannot be processed safely, such as a `.bin` OLE object or another unknown attachment, it is removed from the exported document. Where a Word page still points to it, an empty object stays so that the file opens. The scan and export warnings name the removed file.
- In reversible mode, removed files are stored inside the encrypted mapping file so restore can put them back.
- In permanent-mask mode, removed files cannot be restored.

## Two export modes

Reversible pseudonymisation is the default. It writes an encrypted mapping file so you can restore the originals later.

Permanent-mask mode uses markers such as `[[MASK_PERSON_1]]`, so the same original value becomes the same marker throughout the document, but it writes no mapping file. Nothing stored locally can restore the originals. The tool warns you before export that this mode cannot be undone. Restore refuses a permanently masked document with that explanation. A masked `.txt` file ends with the marker `[[PIIVAULT_PERMANENT_MASK]]` so restore can recognise it.

- Command line: add `--permanent` to `export` or `pseudonymise`.
- Desktop GUI and local browser UI: tick **Permanent mask (cannot be undone)** and confirm the warning.

The same value written another way, such as `TAN WEI MING` for `Tan Wei Ming`, gets a numbered form of the same placeholder: `[[PERSON_1]]` and `[[PERSON_1_2]]`. Both forms appear in the review list, and restore returns each one exactly.

## When an export stops

Before it writes anything, PII Vault rescans the finished document, including hidden parts and PDF objects that no page uses. The export stops, and no file is written, if:

- an accepted original value is still present. The message says how many, without repeating them.
- the document has something PII Vault cannot read, such as pictures, scanned pages, or damaged parts.

A person then decides. Check the document, and export again only if you are satisfied.

- Desktop GUI: read the list, then choose **Export anyway** or **Go back**.
- Local browser UI: tick **I have checked these points and want to export anyway**. Any change to your choices clears the tick.
- Command line: type `export anyway` when asked. In a script the command ends with exit code 3, and `--export-anyway` repeats it after a person has checked.

## Mapping and review files

New mapping files and CLI review files are encrypted with a passphrase you choose. Encryption uses AES-256-GCM and scrypt. The passphrase is not stored in the mapping file, the review file, the document, or the logs.

- Command line: you are prompted for the passphrase. For scripts and tests, set `PII_VAULT_PASSPHRASE`.
- Desktop GUI and local browser UI: enter the passphrase on the export and restore forms. The desktop GUI also asks you to confirm the passphrase before a reversible export.
- Restore of a new mapping file needs the same passphrase. A wrong passphrase fails and does not write a restored document.
- Older plaintext mapping or review files can still be opened, but the tool warns that they are unprotected.

## Limits and unhandled cases

Check these before you rely on an export:

- Detection is heuristic. False positives and missed items are both possible. Use the review step.
- Images, scanned PDFs, and handwriting are not read. There is no OCR, so an export with pictures waits for your confirmation.
- Embedded files that are not `.txt`, `.docx`, or `.pdf` are removed from the export rather than rewritten.
- Password-protected PDFs are rejected.
- A name missing from the bundled lists is found only where the words around it show that it is a name. Many names in ordinary sentences are missed, and names from outside Singapore most of all. See "How much it catches".
- A short surname by itself, such as "Tan" after "Tan Wei Ming", is not linked to the full name, because it is too common. Add it in review.
- Chinese names inside a Chinese sentence are found only beside a label or title.
- Unlabelled dates, unlabelled account numbers, and free-text descriptions of a person can be missed.
- Word replacement keeps paragraphs, tables, headers, comments, and formatting. A placeholder takes the formatting of the first letter it replaces.
- Some PDFs cannot be rewritten in place. In that case PII Vault writes a simplified text PDF and says so. Visual layout may change, and letters outside the Latin alphabet, such as Chinese characters, are lost from that PDF. The app warns you when this happens.
- The mapping file contains the original personal data. Anyone with that file and the passphrase can reverse the placeholders.

## Install on Windows

1. Install [Python 3.10 or later](https://www.python.org/downloads/) and tick **Add python.exe to PATH**.
2. Open this folder in Command Prompt or PowerShell.
3. For the native desktop window, double-click `start-gui.bat`, or run:

```bat
py -3 -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[gui]"
python -m pii_vault gui
```

The desktop window runs entirely on this computer. It does not start a local web server and does not open a browser.

To use the local browser UI instead, double-click `start.bat`, or run:

```bat
py -3 -m venv .venv
.venv\Scripts\activate
python -m pip install -e .
python -m pii_vault serve
```

The local page opens at [http://127.0.0.1:8765/](http://127.0.0.1:8765/). It listens only on this computer.

On macOS or Linux, use `start-gui.sh` for the desktop window or `start.sh` for the local browser UI.

## Desktop GUI

```bat
pii-vault gui
python -m pii_vault gui
```

Install the GUI extra first: `python -m pip install -e ".[gui]"`. The window calls the same offline scan, review, export, and restore code as the command line.

1. Open **Scan & Review**, choose a `.docx`, `.pdf`, or `.txt` file, or drop it onto the file area. The original is read from its path on disk.
2. Accept or reject detections, add any missed terms, and read the scan warnings.
3. Export in reversible mode with a passphrase and confirmation, or tick **Permanent mask (cannot be undone)** and confirm the warning.
4. Use the **Restore** tab with the pseudonymised document, the `.pii-map.json` mapping file, and the same passphrase.

### Paste text for an AI assistant

Use the **Paste text** tab when you do not need a file.

1. Paste your text and choose **Scan pasted text**.
2. Accept or reject detections, add anything that was missed, then choose **Clean text**.
3. Read the cleaned text, copy it, and paste it into your AI assistant.
4. Paste the answer back and choose **Restore answer**. The tool says if a placeholder was changed, is unknown, or did not come back.

A person keeps the same placeholder in every text of one conversation, and a new person always gets a new number. **Start a new conversation** when you begin an unrelated chat.

PII Vault writes none of this to disk. It keeps the originals in memory, so closing the window or starting a new conversation forgets them, and older answers can no longer be restored. PII Vault asks before it does that. Use a document export when you need to restore later.

Your clipboard is outside PII Vault's control. If clipboard history or clipboard sync is on in Windows, it may keep the original text you copied and the restored answer.

A status banner in the window states that processing is local and offline, with no network calls and no AI.

## Standalone Windows executable

You can build a single-file Windows `.exe` that opens the desktop GUI:

```bat
py -3 -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[gui]" pyinstaller
pyinstaller --noconfirm scripts\pii_vault_gui.spec
```

Or run `scripts\build_windows_exe.bat`. The executable is written to `dist\PIIVault.exe`.

The build is unsigned. Windows SmartScreen may warn that the publisher is unknown. That warning is expected for an unsigned binary. Only run a build you produced yourself or otherwise trust.

## Command line

```bat
pii-vault scan letter.docx
pii-vault export letter.docx --review letter.docx.review.json
pii-vault export letter.docx --review letter.docx.review.json --permanent
pii-vault restore letter.pseudonymised.docx --map letter.pii-map.json
pii-vault gui
pii-vault serve
```

`scan` writes an encrypted review file and prints the detections. Use the desktop GUI or the local browser UI to accept or reject items, or pass `--reject` and `--add` on export. `--yes` accepts every detection without review and is meant for tests, not for documents you will share. It does not skip the check in "When an export stops".

## Review, export, restore

1. Scan the document.
2. Accept or reject each detection. Add anything the scan missed.
3. Export. The default reversible mode asks for a passphrase and writes a pseudonymised document plus an encrypted `.pii-map.json` mapping file. Permanent-mask mode writes only the masked document.
4. Share only the exported document.
5. To restore a reversible export, use the pseudonymised document, the mapping file, and the same passphrase. A permanently masked export cannot be restored.

Keep the mapping file and passphrase local. Do not send them to an AI assistant or attach them to the shared document.

### If the AI changed the placeholders

Restore accepts small changes to a placeholder, such as `[PERSON_1]`, `PERSON_1`, `[[Person_1]]`, or `\[\[PERSON\_1\]\]`. It leaves ordinary words such as "Person 1" alone. After a restore, the tool says how many placeholders it recognised in another spelling, how many no longer appear, and which ones the mapping file does not have. Read those notes, because an AI can also drop or invent a placeholder.

## How much it catches

Measured on 30 Dec 2026 with made-up text only. A detail counts as caught only when all of it is replaced.

| Test text | Details | Before | Now |
| --- | --- | --- | --- |
| Singapore-style documents used to write the rules | 93 | 56% | 90% |
| Singapore-style documents set aside while writing the rules | 82 | 59% | 98% |
| Names in sentences from another project, not looked at beforehand | 432 | 13% | 22% |

The last row is the fairest, because the first two sets and the rules have the same author. It uses half of the sentences in Microsoft's `presidio-research` data set, whose names are mostly European and American. After those sentences had been read, more rules were added, and the same half scored 29%. That figure is not a fair test, since the rules came after the reading.

So expect most Singapore names in letters, forms, and minutes to be found, and many other names to be missed. The review step is where a person catches the rest.

## Tests

```bat
python -m pip install -e ".[dev,gui]"
pytest -q
```

Tests use synthetic documents only. They supply the passphrase through `PII_VAULT_PASSPHRASE`. Desktop GUI tests run headlessly with `QT_QPA_PLATFORM=offscreen`.

`tests/test_accuracy.py` fails when a change makes detection worse on the labelled documents in `tests/accuracy`. Run `python scripts/accuracy.py --details` to see what is missed.

## Licence and data

This repository is private. Do not commit real personal data. Sample files under `samples/` are synthetic.
