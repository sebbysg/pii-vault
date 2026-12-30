"""Fail when a change makes detection worse on the made-up documents.

Raise a floor when a change improves the score. Never lower one to make a
change pass, and never write a rule to fix a miss in ``held_out``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from accuracy import score_set  # noqa: E402


@pytest.mark.parametrize(
    ("name", "least_caught", "most_wrong"),
    [("development", 84, 1), ("held_out", 80, 4)],
)
def test_detection_does_not_get_worse(name, least_caught, most_wrong):
    score = score_set(name)
    assert sum(score.caught.values()) >= least_caught, score.missed
    assert len(score.wrong) <= most_wrong, score.wrong
