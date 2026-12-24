from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

TEST_PASSPHRASE = "synthetic-test-passphrase"

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


@pytest.fixture(scope="session")
def samples_dir(tmp_path_factory) -> Path:
    from make_samples import write_docx, write_pdf, write_txt

    # Generate into the repo samples folder so the committed fixtures stay synthetic.
    write_txt()
    write_docx()
    write_pdf()
    return ROOT / "samples"


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture(autouse=True)
def passphrase_env(monkeypatch) -> str:
    monkeypatch.setenv("PII_VAULT_PASSPHRASE", TEST_PASSPHRASE)
    return TEST_PASSPHRASE
