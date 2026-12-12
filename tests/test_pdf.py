from pathlib import Path
from zipfile import ZipFile

import pikepdf
import pytest
from docx import Document
from openpyxl import load_workbook
from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from formatlas import pdf_tools
from formatlas.caj_tools import CajError, _caj_engine
from formatlas.ebook_tools import EbookError, EbookOptions, ebook_engine
from formatlas.markdown_tools import write_markdown
from formatlas.pdf_tools import PdfCancelled, PdfError, PdfOptions, process_pdf


@pytest.fixture
def sample(tmp_path):
    image_path = tmp_path / "logo.png"
    with Image.new("RGB", (24, 24), "green") as image:
        image.save(image_path)
    source = tmp_path / "örnek.pdf"
    pdf = canvas.Canvas(str(source), pagesize=(360, 216))
    pdf.drawString(25, 175, "First page")
    pdf.drawImage(str(image_path), 252, 150, 64, 40)
    for x in (25, 135, 225):
        pdf.line(x, 80, x, 130)
    for y in (80, 105, 130):
        pdf.line(25, y, 225, y)
    for x, y, text in ((31, 113, "Title"), (141, 113, "Value"), (31, 87, "Item"), (141, 87, "=1+1")):
        pdf.drawString(x, y, text)
    pdf.showPage()
    pdf.drawString(25, 175, "Second page <test>")
    pdf.showPage()
    pdf.save()
    return source


def test_merge_keeps_order_and_split_accepts_page_ranges(sample, tmp_path):
    initial = sample.read_bytes()
    folder = tmp_path / "out"
    (second,) = process_pdf([sample], PdfOptions("split", folder, pages="2"))
    assert "Second page" in PdfReader(second).pages[0].extract_text()
    (merged,) = process_pdf([second, sample], PdfOptions("merge", folder))
    pages = PdfReader(merged).pages
    assert len(pages) == 3
    assert ["Second page" in page.extract_text() for page in pages] == [True, False, True]
    assert sample.read_bytes() == initial


def test_split_rolls_back_new_outputs_if_publishing_fails(sample, tmp_path, monkeypatch):
    folder = tmp_path / "out"
    folder.mkdir()
    existing = folder / f"{sample.stem}-sayfa-001.pdf"
    existing.write_bytes(b"existing copy")
    publish = pdf_tools._publish

    def fail_second_page(temporary, destination, stem, extension):
        if stem.endswith("-002"):
            raise OSError("Output drive is unavailable")
        return publish(temporary, destination, stem, extension)

    monkeypatch.setattr(pdf_tools, "_publish", fail_second_page)
    with pytest.raises(OSError, match="drive is unavailable"):
        process_pdf([sample], PdfOptions("split", folder))
    assert list(folder.iterdir()) == [existing]
    assert existing.read_bytes() == b"existing copy"


def test_merge_can_compress_without_changing_pages_or_forms(tmp_path):
    sources = [tmp_path / "First.pdf", tmp_path / "Second.pdf"]
    for index, path in enumerate(sources):
        document = canvas.Canvas(str(path), pagesize=(360, 216), pageCompression=0)
        for y in range(10, 155):
            document.drawString(20, y, f"Repeat text from document {index + 1}")
        document.acroForm.textfield(name="reviewer", value=path.stem, x=18, y=175, width=100, height=20)
        document.showPage()
        document.save()
    originals = [path.read_bytes() for path in sources]
    plain, = process_pdf(sources, PdfOptions("merge", tmp_path / "plain", compress_after_merge=False))
    compressed, = process_pdf(sources, PdfOptions("merge", tmp_path / "compressed"))
    assert compressed.stat().st_size < plain.stat().st_size
    actual, baseline = PdfReader(compressed), PdfReader(plain)
    assert [page.extract_text() for page in actual.pages] == [page.extract_text() for page in baseline.pages]
    assert [box.mediabox for box in actual.pages] == [box.mediabox for box in baseline.pages]
    fields = actual.get_fields()
    assert [field["/V"] for name, field in fields.items() if name.endswith(".reviewer")] == ["First", "Second"]
    original_frames = process_pdf([plain], PdfOptions("png", tmp_path / "before", dpi=72))
    compressed_frames = process_pdf([compressed], PdfOptions("png", tmp_path / "after", dpi=72))
    for before, after in zip(original_frames, compressed_frames):
        with Image.open(before) as first, Image.open(after) as second:
            assert first.size == second.size and first.tobytes() == second.tobytes()
    assert [path.read_bytes() for path in sources] == originals


@pytest.mark.parametrize("operation", ["png", "jpg", "images"])
def test_pdf_images_have_expected_dimensions(sample, tmp_path, operation):
    (output,) = process_pdf([sample], PdfOptions(operation, tmp_path / "out", pages="1", dpi=144))
    with Image.open(output) as image:
        assert image.size == ((24, 24) if operation == "images" else (720, 432))


def test_text_word_and_html_exports(sample, tmp_path):
    folder = tmp_path / "out"
    (text,) = process_pdf([sample], PdfOptions("txt", folder, pages="2"))
    assert "Second page <test>" in text.read_text(encoding="utf-8")
    (word,) = process_pdf([sample], PdfOptions("docx", folder, pages="2"))
    assert Document(word).paragraphs[0].text == "Second page <test>"
    (page,) = process_pdf([sample], PdfOptions("html", folder, pages="2"))
    assert "Second page &lt;test&gt;" in page.read_text(encoding="utf-8")


def test_excel_exports_tables_without_creating_formulas(sample, tmp_path):
    folder = tmp_path / "out"
    (output,) = process_pdf([sample], PdfOptions("xlsx", folder, pages="1"))
    with output.open("rb") as stream:
        workbook = load_workbook(stream)
        assert workbook.active["A2"].value == "Item"
        assert workbook.active["B2"].value == "=1+1"
        assert workbook.active["B2"].data_type == "s"
    (legacy,) = process_pdf([sample], PdfOptions("xls", folder, pages="1"))
    assert legacy.read_bytes()[:8] == bytes.fromhex("D0CF11E0A1B11AE1")


def test_pdf_password_and_invalid_ranges(sample, tmp_path):
    source = tmp_path / "password.pdf"
    with PdfWriter(clone_from=sample) as writer:
        writer.encrypt("sample-pdf-password", algorithm="AES-256")
        writer.write(source)
    folder = tmp_path / "out"
    with pytest.raises(PdfError):
        process_pdf([source], PdfOptions("txt", folder, password="wrong"))
    with pytest.raises(PdfError, match="Sayfa numaraları"):
        process_pdf([source], PdfOptions("txt", folder, password="sample-pdf-password", pages="3"))
    assert not list(folder.iterdir())
    (result,) = process_pdf([source], PdfOptions("jpg", folder, password="sample-pdf-password", pages="1"))
    assert result.is_file()


def test_encrypt_decrypt_and_compress_keep_document_and_opening_password(tmp_path):
    source = tmp_path / "form.pdf"
    pdf = canvas.Canvas(str(source), pagesize=(360, 216), pageCompression=0)
    for y in range(10, 155):
        pdf.drawString(18, y, "Compression fixture")
    pdf.acroForm.textfield(name="reviewer", value="Formatlas", x=18, y=175, width=100, height=20)
    pdf.bookmarkPage("start")
    pdf.addOutlineEntry("First page", "start")
    pdf.showPage()
    pdf.save()
    original = source.read_bytes()
    folder = tmp_path / "out"
    password = "Güçlü parola 88"
    encrypted, = process_pdf([source], PdfOptions("encrypt", folder, new_password=password))
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.Pdf.open(encrypted)
    with pikepdf.Pdf.open(encrypted, password=password) as document:
        assert document.encryption.R == 6
    compressed, = process_pdf([encrypted], PdfOptions("compress", folder, password=password))
    assert compressed.stat().st_size < encrypted.stat().st_size
    with pikepdf.Pdf.open(compressed, password=password) as document:
        assert document.is_encrypted
    with pytest.raises(PdfError, match="parolası eksik veya yanlış"):
        process_pdf([compressed], PdfOptions("decrypt", folder, password="incorrect"))
    decrypted, = process_pdf([compressed], PdfOptions("decrypt", folder, password=password))
    reader = PdfReader(decrypted)
    assert not reader.is_encrypted
    assert reader.get_fields()["reviewer"]["/V"] == "Formatlas"
    assert reader.pages[0]["/Annots"][0].get_object()["/AP"]["/N"]
    assert reader.outline[0].title == "First page"
    assert source.read_bytes() == original
    assert sorted(folder.iterdir()) == sorted([encrypted, compressed, decrypted])


def test_images_to_pdf_uses_list_order_and_image_dimensions(tmp_path):
    first, second = tmp_path / "first.png", tmp_path / "second.tga"
    with Image.new("RGBA", (40, 70), (200, 80, 0, 125)) as image:
        image.save(first)
    with Image.new("RGB", (80, 32), "blue") as image:
        image.save(second)
    pdf, = process_pdf([second, first], PdfOptions("from-images", tmp_path / "out", dpi=72))
    reader = PdfReader(pdf)
    assert [(p.mediabox.width, p.mediabox.height) for p in reader.pages] == [(80, 32), (40, 70)]
    assert all(len(page.images) == 1 for page in reader.pages)


def test_images_to_pdf_keeps_distinct_image_shapes_with_identical_pixel_bytes(tmp_path):
    paths = [tmp_path / "wide.png", tmp_path / "tall.png"]
    colors = [(220, 10, 10, 128)] * 6 + [(10, 10, 220, 255)] * 6
    for path, size in zip(paths, ((4, 3), (3, 4))):
        with Image.new("RGBA", size) as image:
            image.putdata(colors)
            image.save(path)

    pdf, = process_pdf(paths, PdfOptions("from-images", tmp_path / "out", dpi=72))
    for page, size in zip(PdfReader(pdf).pages, ((4, 3), (3, 4))):
        embedded = next(iter(page.images)).image
        assert embedded.size == size
        assert list(embedded.get_flattened_data()) == colors


def test_markdown_exports_word_heading_and_table(tmp_path):
    source = tmp_path / "report.docx"
    document = Document()
    document.add_heading("Quarterly report", level=1)
    table = document.add_table(rows=2, cols=2)
    for row, values in zip(table.rows, [("Item", "Quantity"), ("Apples", "12")]):
        for cell, value in zip(row.cells, values):
            cell.text = value
    document.save(source)

    output, = process_pdf([source], PdfOptions("markdown", tmp_path / "out"))
    markdown = output.read_text(encoding="utf-8")
    assert output.suffix == ".md"
    assert "# Quarterly report" in markdown
    assert "| Item | Quantity |" in markdown
    assert "| Apples | 12 |" in markdown


def test_markdown_exports_encrypted_pdf_without_publishing_decrypted_copy(sample, tmp_path):
    source = tmp_path / "locked.pdf"
    with PdfWriter(clone_from=sample) as writer:
        writer.encrypt("extract-password", algorithm="AES-256")
        writer.write(source)
    original = source.read_bytes()
    destination = tmp_path / "out"

    with pytest.raises(PdfError, match="parolası eksik veya yanlış"):
        process_pdf([source], PdfOptions("markdown", destination, password="wrong"))
    output, = process_pdf([source], PdfOptions("markdown", destination, password="extract-password"))
    assert "Second page <test>" in output.read_text(encoding="utf-8")
    assert list(destination.iterdir()) == [output]
    assert source.read_bytes() == original


def test_markdown_does_not_overwrite_existing_files_during_pdf_decryption(sample, tmp_path):
    source = tmp_path / "encrypted.pdf"
    with PdfWriter(clone_from=sample) as writer:
        writer.encrypt("extract-password", algorithm="AES-256")
        writer.write(source)
    existing = tmp_path / "unlocked.pdf"
    existing.write_bytes(sample.read_bytes())
    output = tmp_path / "result.md"

    write_markdown(source, output, password="extract-password")

    assert "Second page <test>" in output.read_text(encoding="utf-8")
    assert existing.read_bytes() == sample.read_bytes()
    assert set(tmp_path.iterdir()) == {source, sample, existing, output, tmp_path / "logo.png"}


def test_caj_exports_pdf_payload_and_keeps_failed_input_out_of_outputs(sample, tmp_path):
    try:
        _caj_engine()
    except CajError:
        pytest.skip("CAJ engine has not been fetched")
    source = tmp_path / "Belge örneği.caj"
    original = sample.read_bytes()
    source.write_bytes(original)
    output_dir = tmp_path / "out"
    result, = process_pdf([source], PdfOptions("caj-pdf", output_dir))
    assert result.name == "Belge örneği.pdf"
    assert "Second page <test>" in PdfReader(result).pages[1].extract_text()
    assert source.read_bytes() == original

    malformed = tmp_path / "invalid.caj"
    malformed.write_bytes(b"CAJ\x00unreadable content")
    with pytest.raises(PdfError, match="dönüştürülemedi"):
        process_pdf([malformed], PdfOptions("caj-pdf", output_dir))
    assert list(output_dir.iterdir()) == [result]


def test_ebook_converts_legacy_and_modern_kindle_and_preserves_turkish_text(tmp_path):
    try:
        engine = ebook_engine()
    except EbookError:
        pytest.skip("Calibre is unavailable")
    source = tmp_path / "Kitap.html"
    source.write_text(
        '<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>Gökyüzü Hikâyesi</title></head>'
        '<body><h1>Birinci bölüm</h1><p>Gökyüzü ve yağmur.</p><h1>İkinci bölüm</h1><p>Türkçe içerik.</p></body></html>',
        encoding="utf-8",
    )
    original = source.read_bytes()
    destination = tmp_path / "converted"
    epub, = process_pdf([source], PdfOptions("ebook", destination, ebook=EbookOptions("epub", engine.parent)))
    for fmt in ("azw", "azw3"):
        output, = process_pdf([epub], PdfOptions("ebook", destination, ebook=EbookOptions(fmt, engine.parent)))
        assert output.suffix == f".{fmt}" and output.read_bytes()[60:68] == b"BOOKMOBI"
        restored, = process_pdf([output], PdfOptions("ebook", destination, ebook=EbookOptions("epub", engine.parent)))
        with ZipFile(restored) as book:
            text = b"\n".join(book.read(name) for name in book.namelist() if name.endswith((".html", ".xhtml"))).decode("utf-8")
            assert "İkinci bölüm" in text and "Gökyüzü ve yağmur." in text
    assert source.read_bytes() == original
    marks = []
    with pytest.raises(PdfCancelled):
        process_pdf([epub], PdfOptions("ebook", tmp_path / "cancelled", ebook=EbookOptions("mobi", engine.parent)),
                    progress=marks.append, cancelled=lambda: bool(marks))
    assert not list((tmp_path / "cancelled").iterdir())
