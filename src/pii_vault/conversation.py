"""Clean pasted text for an AI assistant, and restore its answers.

Everything stays in memory. Nothing is written to disk, so the placeholders of
a conversation can be restored only while the conversation is open.
"""

from __future__ import annotations

from pathlib import Path

from pii_vault.detect import find_value
from pii_vault.documents.base import DocumentBundle, TextChunk
from pii_vault.engine import (
    ExportBlocked,
    accepted_forms,
    count_manual_items,
    link_names,
    preview_placeholders,
    scan_bundle,
)
from pii_vault.leakcheck import check_text
from pii_vault.mapping import MappingFile, build_mapping
from pii_vault.matching import apply_pairs, find_tokens
from pii_vault.review import Detection, ReviewSession, add_manual_detection

LOCATION = "pasted text"
LEFTOVER_REASON = (
    "{count} accepted value(s) are still in the cleaned text, for example written without spaces."
)


def _bundle(text: str) -> DocumentBundle:
    return DocumentBundle(Path(LOCATION), "text", [TextChunk(LOCATION, text)])


class Conversation:
    """Texts sent to one AI chat. A person keeps one placeholder throughout."""

    def __init__(self) -> None:
        self.mapping = MappingFile(created="", source_name=LOCATION, source_sha256="")
        self._reserved: set[str] = set()
        self._expected: set[str] = set()

    @property
    def has_entries(self) -> bool:
        return bool(self.mapping.entries)

    def scan(self, text: str) -> ReviewSession:
        session = scan_bundle(_bundle(text))
        listed = {item.value for item in session.detections}
        # What a person accepted earlier counts here too, even where the
        # rules would miss it. "Vikram" inside "Vikram Desai" does not.
        rest = apply_pairs(text, [(value, "\n") for value in listed])
        for entry in sorted(self.mapping.entries, key=lambda item: -len(item.original)):
            spans = find_value(rest, entry.original, entry.type)
            for value in dict.fromkeys(span.value for span in spans):
                same = [span for span in spans if span.value == value]
                session.detections.append(
                    Detection(
                        id=f"k{len(session.detections) + 1}",
                        type=entry.type,
                        value=value,
                        count=len(same),
                        locations=[LOCATION],
                        contexts=[same[0].context],
                    )
                )
            rest = apply_pairs(rest, [(span.value, "\n") for span in spans])
        return session

    def add_missed(self, session: ReviewSession, text: str, value: str, pii_type: str) -> int:
        """Add an item and say how often the text has it."""
        item = add_manual_detection(session, value, pii_type)
        count_manual_items(session, _bundle(text))
        return item.count

    def placeholders(self, session: ReviewSession, text: str) -> dict[tuple[str, str], str]:
        return preview_placeholders(
            session, known=self.mapping.entries, reserved=self._reserved | _tokens(text)
        )

    def clean(self, text: str, session: ReviewSession, confirmed: bool = False) -> str:
        """Replace the accepted items.

        Raises ExportBlocked when an accepted value is still there. Pass
        ``confirmed=True`` only after a person has read the reason.
        """
        forms = accepted_forms(session, _bundle(text))
        reserved = self._reserved | _tokens(text)
        known = self.mapping.entries
        mapping = build_mapping(
            forms,
            source_name=LOCATION,
            same_as=link_names([(entry.type, entry.original) for entry in known] + forms),
            reserved=reserved,
            known=known,
        )
        # Only what was accepted for this text. An earlier item can be left in.
        chosen = {original for _, original in forms}
        pairs = [pair for pair in mapping.forward_pairs() if pair[0] in chosen]
        cleaned = apply_pairs(text, pairs)
        kept = [item.value for item in session.detections if not item.accepted]
        remaining = check_text(cleaned, sorted(chosen), kept).remaining
        if remaining and not confirmed:
            raise ExportBlocked([LEFTOVER_REASON.format(count=remaining)])
        self.mapping, self._reserved = mapping, reserved
        self._expected = {token for _, token in pairs if token in cleaned}
        return cleaned

    def restore(self, answer: str) -> tuple[str, list[str]]:
        """Put the originals back, and say what a person should check."""
        notes = self.mapping.placeholder_notes(
            answer,
            expected=self._expected,
            missing_from="they do not belong to this conversation",
        )
        return apply_pairs(answer, self.mapping.reverse_pairs()), notes


def _tokens(text: str) -> set[str]:
    return {token.placeholder for token in find_tokens(text)}
