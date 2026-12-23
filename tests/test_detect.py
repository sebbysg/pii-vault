from pii_vault.detect import detect, nric_checksum_ok


SYNTHETIC = """
Name: Tan Wei Ming
NRIC: S1234567D
Email: wei.ming.tan@example.com
Phone: +65 9123 4567
Mobile 8765 4321
Date of birth: 12/03/1988
Address: Blk 123 Example Street #04-56 Singapore 018956
Bank account: 123-456789-001
Contact Siti Aisyah binti Rahman
"""


def values_of(pii_type: str) -> set[str]:
    return {span.value for span in detect(SYNTHETIC) if span.type == pii_type}


def test_nric_checksum_accepts_known_synthetic_value():
    assert nric_checksum_ok("S1234567D")
    assert not nric_checksum_ok("S1234567A")


def test_detects_singapore_identifiers():
    found = {(span.type, span.value) for span in detect(SYNTHETIC)}
    assert ("NRIC", "S1234567D") in found
    assert ("EMAIL", "wei.ming.tan@example.com") in found
    assert any(span.type == "PHONE" and "9123" in span.value for span in detect(SYNTHETIC))
    assert any(span.type == "PHONE" and "8765" in span.value for span in detect(SYNTHETIC))
    assert ("DOB", "12/03/1988") in found
    assert any(span.type == "ACCOUNT" and "123-456789-001" in span.value for span in detect(SYNTHETIC))
    spans = detect(SYNTHETIC)
    assert any(
        (span.type == "POSTAL" and span.value == "018956")
        or (span.type == "ADDRESS" and "018956" in span.value)
        for span in spans
    )
    assert any(span.type == "ADDRESS" and "Example Street" in span.value for span in spans)


def test_detects_names():
    names = values_of("PERSON")
    assert any("Tan Wei Ming" in name for name in names)
    assert any(name == "Siti Aisyah binti Rahman" or name.endswith("Siti Aisyah binti Rahman") for name in names)


def test_does_not_treat_plain_words_as_nric():
    spans = detect("The meeting is on Tuesday in Singapore.")
    assert all(span.type != "NRIC" for span in spans)
