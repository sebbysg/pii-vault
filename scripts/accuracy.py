"""Score how much PII Vault catches on made-up, labelled documents.

Run ``python scripts/accuracy.py`` for the summary, or add ``--details`` to
list what was missed.

The documents in ``tests/accuracy`` mark each detail as «TYPE|value».
``development`` holds the documents the rules were written against.
``held_out`` was written before the rules and kept aside. When you add a rule
because of a held-out miss, move that document to ``development`` and write a
new one.

These scores show whether a change makes detection better or worse. They do
not say how much it catches in real documents: the rules and both sets have
the same author, so both scores flatter the rules. On sentences from elsewhere
the score for names is far lower. See "How much it catches" in the README.
"""

from __future__ import annotations

import re
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pii_vault.engine import scan_file  # noqa: E402
from pii_vault.matching import replacement_spans  # noqa: E402

DOCUMENTS = ROOT / "tests" / "accuracy"
SETS = ("development", "held_out")
LABEL_RE = re.compile(r"«(\w+)\|([^»]*)»")


@dataclass
class Score:
    total: Counter = field(default_factory=Counter)
    caught: Counter = field(default_factory=Counter)
    missed: list[tuple[str, str, str]] = field(default_factory=list)
    wrong: list[tuple[str, str]] = field(default_factory=list)

    def recall(self, kind: str | None = None) -> float:
        """Share of details fully replaced. Half a name counts as a miss."""
        if kind:
            return self.caught[kind] / self.total[kind]
        return self.caught.total() / self.total.total()

    def precision(self) -> float:
        """Share of replacements that covered a real detail."""
        return self.caught.total() / (self.caught.total() + len(self.wrong))


def read_labels(marked: str) -> tuple[str, list[tuple[int, int, str]]]:
    text, details, position = "", [], 0
    for match in LABEL_RE.finditer(marked):
        text += marked[position : match.start()]
        details.append((len(text), len(text) + len(match.group(2)), match.group(1)))
        text += match.group(2)
        position = match.end()
    return text + marked[position:], details


def score_set(name: str) -> Score:
    score = Score()
    with tempfile.TemporaryDirectory(prefix="pii-vault-accuracy-") as folder:
        for path in sorted((DOCUMENTS / name).glob("*.txt")):
            text, details = read_labels(path.read_text(encoding="utf-8"))
            document = Path(folder) / path.name
            document.write_text(text, encoding="utf-8")
            pairs = [(item.value, "x") for item in scan_file(document).detections]
            spans = replacement_spans(text, pairs)
            hidden = {index for start, end, _ in spans for index in range(start, end)}
            for start, end, kind in details:
                score.total[kind] += 1
                if all(i in hidden for i in range(start, end) if text[i].isalnum()):
                    score.caught[kind] += 1
                else:
                    score.missed.append((path.stem, kind, text[start:end]))
            for start, end, _ in spans:
                if not any(start < stop and end > begin for begin, stop, _ in details):
                    score.wrong.append((path.stem, text[start:end]))
    return score


def main() -> None:
    for name in SETS:
        score = score_set(name)
        print(f"{name}: caught {score.caught.total()} of {score.total.total()} ({score.recall():.0%}), "
              f"{len(score.wrong)} wrong replacements")
        for kind in sorted(score.total):
            print(f"  {kind:12} {score.caught[kind]} of {score.total[kind]}")
        if "--details" in sys.argv:
            for document, kind, value in score.missed:
                print(f"  missed {kind} in {document}: {value}")
            for document, value in score.wrong:
                print(f"  wrong in {document}: {value}")


if __name__ == "__main__":
    main()
