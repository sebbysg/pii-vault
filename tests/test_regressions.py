"""One test for each fault found in the December 2026 review.

All names, numbers, and addresses are made up.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfReader

from pii_vault.detect import detect, nric_checksum_ok
from pii_vault.engine import add_missed_item, export_file, restore_file, scan_file

from conftest import TEST_PASSPHRASE
from helpers import RELS, W, docx_part, make_docx, make_pdf, recoverable_text, run, undeclared_prefixes

NAME = "Tan Wei Ming"
MODES = ("pseudonymise", "permanent-mask")


def export(source: Path, mode: str = "pseudonymise", add: tuple = (), **options) -> Path:
    session = scan_file(source)
    for value, pii_type in add:
        add_missed_item(session, value, pii_type)
    output = source.with_name(f"out-{source.name}")
    export_file(source, output, mapping_for(source), session, TEST_PASSPHRASE, mode=mode, **options)
    return output


def mapping_for(source: Path) -> Path:
    return source.with_name("doc.pii-map.json")


def restore(source: Path, output: Path) -> Path:
    restored = source.with_name(f"restored-{source.name}")
    restore_file(output, restored, mapping_for(source), TEST_PASSPHRASE)
    return restored


def round_trip(folder: Path, text: str, add: tuple = ()) -> tuple[str, str]:
    source = folder / "doc.txt"
    source.write_text(text, encoding="utf-8")
    output = export(source, add=add)
    return output.read_text(encoding="utf-8"), restore(source, output).read_text(encoding="utf-8")


def people(text: str) -> set[str]:
    return {span.value for span in detect(text) if span.type == "PERSON"}


def ids(text: str) -> set[str]:
    return {span.value for span in detect(text) if span.type == "NRIC"}


# 1. Hidden originals in PDF exports


@pytest.mark.parametrize("mode", MODES)
def test_pdf_export_drops_the_original_page_text(workdir: Path, mode: str):
    output = export(make_pdf(workdir / "a.pdf", [f"Name: {NAME}"]), mode)
    assert NAME not in recoverable_text(output)
    assert "PERSON_1" in PdfReader(str(output)).pages[0].extract_text()


def test_sample_pdf_export_drops_the_original_page_text(samples_dir: Path, workdir: Path):
    source = workdir / "letter.pdf"
    source.write_bytes((samples_dir / "synthetic_letter.pdf").read_bytes())
    text = recoverable_text(export(source))
    for value in (NAME, "S1234567D", "wei.ming.tan@example.com", "9123 4567"):
        assert value not in text


@pytest.mark.parametrize("mode", MODES)
def test_pdf_comment_drawing_is_removed(workdir: Path, mode: str):
    source = make_pdf(
        workdir / "a.pdf",
        ["Meeting notes"],
        comment=f"Checked by {NAME}",
        drawn_comment=f"Checked by {NAME}",
    )
    output = export(source, mode)
    assert NAME not in recoverable_text(output)
    assert "PERSON_1" in str(PdfReader(str(output)).pages[0].annotations[0].get_object()["/Contents"])


def test_pdf_name_that_is_only_drawn_in_a_comment_is_found(workdir: Path):
    source = make_pdf(workdir / "a.pdf", ["Notes"], comment="Stamp", drawn_comment=f"By {NAME}")
    assert NAME in {item.value for item in scan_file(source).detections}
    assert NAME not in recoverable_text(export(source))


@pytest.mark.parametrize("mode", MODES)
def test_pdf_bookmark_is_replaced(workdir: Path, mode: str):
    output = export(make_pdf(workdir / "a.pdf", ["Notes"], bookmark=f"Report on {NAME}"), mode)
    assert NAME not in recoverable_text(output)
    assert "PERSON_1" in PdfReader(str(output)).outline[0].title


def test_pdf_link_address_is_replaced(workdir: Path):
    source = make_pdf(workdir / "a.pdf", ["Contact us"], link="mailto:wei.ming.tan@example.com")
    output = export(source)
    assert "wei.ming.tan@example.com" not in recoverable_text(output)
    assert "wei.ming.tan@example.com" in recoverable_text(restore(source, output))


def test_pdf_file_attached_to_a_comment_is_left_out(workdir: Path):
    source = make_pdf(workdir / "a.pdf", [f"Name: {NAME}"], file_comment=f"Call {NAME}".encode())
    output = export(source)
    assert NAME not in recoverable_text(output)
    assert not PdfReader(str(output)).pages[0].annotations


def test_replacing_a_number_leaves_pdf_drawing_commands_alone(workdir: Path):
    source = make_pdf(workdir / "a.pdf", ["Room 360", "Floor 12"])
    output = export(source, add=(("360", "CUSTOM"), ("12", "CUSTOM")))
    page = PdfReader(str(output)).pages[0]
    assert b"/F1 12 Tf 20 360 Td" in page.get_contents().get_data()
    assert "360" not in page.extract_text()


# 2. Missed names and FINs


def test_capitals_are_replaced_and_restored_exactly(workdir: Path):
    text = "Tan Wei Ming called.\nSigned, TAN WEI MING\nAlso tan wei ming and Tan  Wei Ming.\n"
    exported, restored = round_trip(workdir, text)
    assert "wei" not in exported.lower()
    assert "[[PERSON_1]] called" in exported
    assert "[[PERSON_1_2]]" in exported  # The same person, written another way.
    assert "[[PERSON_2]]" not in exported
    assert restored == text


def test_capitals_are_listed_for_review_and_can_be_rejected(workdir: Path):
    source = workdir / "doc.txt"
    source.write_text("Tan Wei Ming\nTAN WEI MING\n", encoding="utf-8")
    session = scan_file(source)
    capitals = [item for item in session.detections if item.value == "TAN WEI MING"]
    assert len(capitals) == 1
    capitals[0].accepted = False
    output = workdir / "out.txt"
    export_file(source, output, mapping_for(source), session, TEST_PASSPHRASE)
    assert output.read_text(encoding="utf-8") == "[[PERSON_1]]\nTAN WEI MING\n"


def test_added_item_is_replaced_in_every_form(workdir: Path):
    exported, restored = round_trip(workdir, "Project Bluebird. PROJECT BLUEBIRD.\n", (("Project Bluebird", "CUSTOM"),))
    assert "bluebird" not in exported.lower()
    assert restored == "Project Bluebird. PROJECT BLUEBIRD.\n"


@pytest.mark.parametrize(
    "value",
    # M1234567K is the public test value in FormSG, the Singapore Government form builder.
    ["M1234567K", "M3960741N", "S1234567D", "F1234567N", "G1234567X", "T1234567J"],
)
def test_valid_nric_and_fin_series(value: str):
    assert nric_checksum_ok(value)
    assert ids(f"FIN {value}") == {value}


def test_every_m_series_remainder_is_recognised():
    weights = (2, 7, 6, 5, 4, 3, 2)
    letters = "XWUTRQPNJLK"
    for number in range(1234500, 1234600):
        total = 3 + sum(int(digit) * weight for digit, weight in zip(str(number), weights))
        assert nric_checksum_ok(f"M{number}{letters[total % 11]}")


def test_mistyped_and_spaced_nric_are_reported():
    assert ids("NRIC S1234567A") == {"S1234567A"}
    assert ids("NRIC S 1234567 D") == {"S 1234567 D"}


@pytest.mark.parametrize(
    "name",
    [
        "Muthu Krishnan",
        "Kavitha Subramaniam",
        "Rajesh s/o Kumar",
        "Anitha d/o Raman",
        "Siti Aisyah binti Rahman",
        "TAN WEI MING",
        "MUHAMMAD FAIZAL BIN ISMAIL",
        "June Tan",
        "陈伟明",
        "歐陽志明",
    ],
)
def test_names_are_found_in_a_sentence(name: str):
    assert name in people(f"Yesterday {name} attended the briefing.")


def test_name_beside_a_place_or_greeting_is_found_alone():
    assert people("Dear Tan Wei Ming, welcome.") == {NAME}
    assert people("Tan Wei Ming Singapore 2026") == {NAME}
    assert people("Name: Tan Wei Ming\nBring the folder.") == {NAME}


def test_name_wrapped_over_two_lines_is_found():
    line = "The committee met on Friday and it was agreed that Tan Wei\nMing would write the report."
    assert "Tan Wei\nMing" in people(line)


def test_ordinary_text_is_not_reported_as_names():
    text = (
        "THE PROJECT STATUS REPORT\nThe Annual General Meeting is in March. "
        "Please read the Terms and Conditions. 今天天气很好，我们去公园。"
    )
    assert people(text) == set()


def test_chinese_name_round_trip(workdir: Path):
    text = "陈伟明先生 will attend.\n联系人：林美玲\n"
    exported, restored = round_trip(workdir, text)
    assert "陈伟明" not in exported and "林美玲" not in exported
    assert restored == text


def test_short_value_does_not_break_placeholders(workdir: Path):
    text = "Name: Tan Wei Ming. SO agreed, and SONG did not.\n"
    exported, restored = round_trip(workdir, text, (("SO", "PERSON"),))
    assert exported == "Name: [[PERSON_1]]. [[PERSON_2]] agreed, and SONG did not.\n"
    assert restored == text


# 3. Damaged Word exports


def test_docx_keeps_the_declarations_word_needs(workdir: Path):
    source = make_docx(workdir / "a.docx", f"<w:p>{run(NAME)}</w:p>")
    output = export(source)
    assert undeclared_prefixes(docx_part(output)) == []
    assert undeclared_prefixes(docx_part(restore(source, output))) == []


def test_docx_text_is_not_moved_into_a_deletion_or_field_code(workdir: Path):
    sentence = "Dear Tan Wei Ming, your visit is Monday."
    deleted = f'<w:p><w:del w:id="1" w:author="Alex Example">{run("Old words ", "delText")}</w:del>{run(sentence)}</w:p>'
    field = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'{run("PAGE ", "instrText")}<w:r><w:fldChar w:fldCharType="end"/></w:r>{run(sentence)}</w:p>'
    )
    xml = docx_part(export(make_docx(workdir / "a.docx", deleted + field)))
    assert xml.count(">Dear [[PERSON_1]], your visit is Monday.</w:t>") == 2
    assert ">Old words </w:delText>" in xml
    assert ">PAGE </w:instrText>" in xml


def test_docx_keeps_bold_and_italics_where_they_were(workdir: Path):
    body = (
        f'<w:p>{run("Name: ", props="<w:rPr><w:b/></w:rPr>")}{run("Tan We")}{run("i Ming is well. ")}'
        f'{run("The end", props="<w:rPr><w:i/></w:rPr>")}</w:p>'
    )
    source = make_docx(workdir / "a.docx", body)
    output = export(source)
    xml = docx_part(output)
    assert '<w:rPr><w:b/></w:rPr><w:t xml:space="preserve">Name: </w:t>' in xml
    assert ">[[PERSON_1]]</w:t>" in xml and "> is well. </w:t>" in xml
    assert '<w:rPr><w:i/></w:rPr><w:t xml:space="preserve">The end</w:t>' in xml
    assert "Tan Wei Ming is well." in "".join(
        docx_part(restore(source, output)).replace("</w:t></w:r><w:r><w:t xml:space=\"preserve\">", "").split("\n")
    )


def test_docx_reviewer_initials_do_not_change_the_body(workdir: Path):
    body = (
        f'<w:p>{run("The IT team met Tan Wei Ming.")}</w:p>'
        f'<w:p><w:ins w:id="2" w:author="Ina Tester" w:initials="IT">{run("ok")}</w:ins></w:p>'
    )
    source = make_docx(workdir / "a.docx", body)
    output = export(source)
    xml = docx_part(output)
    assert "The IT team met [[PERSON_" in xml
    assert 'w:initials="IT"' not in xml and "Ina Tester" not in xml
    restored = docx_part(restore(source, output))
    assert 'w:initials="IT"' in restored and 'w:author="Ina Tester"' in restored


def test_docx_charts_diagrams_and_descriptions_are_replaced(workdir: Path):
    drawing = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    chart = 'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"'
    picture = 'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
    source = make_docx(
        workdir / "a.docx",
        f'<w:p><w:r><w:drawing><wp:docPr {picture} id="1" name="x" descr="Photo of Priya Nair"/></w:drawing></w:r></w:p>',
        {
            "word/diagrams/data1.xml": f"<d {drawing}><a:p><a:r><a:t>Lead: Tan Wei </a:t></a:r><a:r><a:t>Ming</a:t></a:r></a:p></d>",
            "word/charts/chart1.xml": f"<c:c {chart}><c:strCache><c:pt><c:v>Goh Seng Huat</c:v></c:pt></c:strCache></c:c>",
        },
    )
    output = export(source)
    assert "Priya Nair" not in docx_part(output)
    assert "PERSON_" in docx_part(output, "word/diagrams/data1.xml")
    assert "PERSON_" in docx_part(output, "word/charts/chart1.xml")


def test_docx_first_page_thumbnail_is_removed(workdir: Path):
    source = make_docx(workdir / "a.docx", f"<w:p>{run(NAME)}</w:p>")
    output = export(source)
    assert "thumbnail" not in docx_part(output, "_rels/.rels")
    with pytest.raises(KeyError):
        docx_part(output, "docProps/thumbnail.jpeg")


def test_docx_removed_object_leaves_no_broken_link(workdir: Path):
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{RELS}/oleObject" Target="embeddings/oleObject1.bin"/>'
        f'<Relationship Id="rId2" Type="{RELS}/hyperlink" Target="mailto:wei.ming.tan@example.com" TargetMode="External"/>'
        "</Relationships>"
    )
    source = make_docx(
        workdir / "a.docx",
        f"<w:p>{run(NAME)}</w:p>",
        {"word/_rels/document.xml.rels": rels, "word/embeddings/oleObject1.bin": b"secret payload"},
    )
    output = export(source)
    assert docx_part(output, "word/embeddings/oleObject1.bin") == ""
    links = docx_part(output, "word/_rels/document.xml.rels")
    assert "mailto:%5B%5BEMAIL_1%5D%5D" in links
    restored = restore(source, output)
    assert docx_part(restored, "word/embeddings/oleObject1.bin") == "secret payload"
    assert "mailto:wei.ming.tan@example.com" in docx_part(restored, "word/_rels/document.xml.rels")


def test_docx_text_box_paragraphs_stay_separate(workdir: Path):
    box = f"<w:txbxContent {W}><w:p>{run('Box for Priya Nair')}</w:p></w:txbxContent>"
    body = f"<w:p>{run('about Tan Wei Ming ')}<w:r><w:pict>{box}</w:pict></w:r>{run('after')}</w:p>"
    xml = docx_part(export(make_docx(workdir / "a.docx", body)))
    assert ">about [[PERSON_1]] </w:t>" in xml
    assert ">Box for [[PERSON_2]]</w:t>" in xml
    assert ">after</w:t>" in xml
