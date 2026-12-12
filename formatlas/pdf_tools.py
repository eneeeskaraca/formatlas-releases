"""PDF page operations and exports for the desktop application."""

from __future__ import annotations

import html
import math
import os
import re
import tempfile
import warnings
from contextlib import ExitStack
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Callable

import pikepdf
from PIL import Image, ImageOps
from pdfminer.pdfexceptions import PDFException
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from pypdfium2 import PdfiumError

from .caj_tools import CAJ_EXTENSIONS, CajCancelled, CajError, export_caj
from .converter import SUPPORTED_EXTENSIONS, _publish, open_raster
from .ebook_tools import EBOOK_INPUTS, EbookCancelled, EbookError, EbookOptions, write_ebook
from .i18n import N_, tr
from .markdown_tools import MARKDOWN_FORMATS, MarkdownError, write_markdown
from .office_tools import OfficeCancelled, OfficeError, export_word

PDF_OPERATIONS = {
    "merge": N_("PDF birleştir"),
    "split": N_("Sayfaları ayrı PDF olarak kaydet"),
    "from-images": N_("Görselleri PDF yap"),
    "compress": N_("PDF sıkıştır"),
    "encrypt": N_("PDF’ye parola ekle"),
    "decrypt": N_("PDF parolasını kaldır"),
    "txt": N_("Metni çıkar (TXT)"),
    "html": N_("Web sayfası olarak kaydet (HTML)"),
    "docx": N_("Word belgesine aktar (DOCX)"),
    "doc": N_("Eski Word biçimine aktar (DOC)"),
    "xlsx": N_("Excel’e aktar (XLSX)"),
    "xls": N_("Eski Excel biçimine aktar (XLS)"),
    "png": N_("Sayfaları PNG’ye dönüştür"),
    "jpg": N_("Sayfaları JPG’ye dönüştür"),
    "images": N_("Gömülü görselleri çıkar (JPG)"),
    "markdown": N_("Belgeyi Markdown’a aktar (MD)"),
    "word-pdf": N_("Word belgesini PDF yap"),
    "caj-pdf": N_("CAJ belgesini PDF yap"),
    "ebook": N_("E-kitap dönüştür"),
}
MAX_RENDER_PIXELS = 80_000_000
GROUPED_PDF_OPERATIONS = frozenset({"merge", "from-images"})
_REWRITE_SUFFIXES = {"compress": "sikistirilmis", "encrypt": "sifreli", "decrypt": "sifresiz"}


class PdfError(Exception):
    """A PDF or an output could not be processed."""


class PdfCancelled(PdfError):
    """The user stopped the export."""


@dataclass(frozen=True)
class PdfOptions:
    operation: str
    output_dir: Path
    password: str | None = None
    pages: str = ""
    dpi: int = 150
    new_password: str | None = None
    ebook: EbookOptions = field(default_factory=EbookOptions)
    compress_after_merge: bool = True

    def __post_init__(self):
        if self.operation not in PDF_OPERATIONS:
            raise PdfError(tr("Geçersiz PDF işlemi."))
        if not 36 <= self.dpi <= 600:
            raise PdfError(tr("Çözünürlük 36–600 DPI arasında olmalı."))
        if self.operation == "encrypt":
            if not self.new_password:
                raise PdfError(tr("Yeni PDF parolasını girin."))
            if len(self.new_password.encode("utf-8")) > 127:
                raise PdfError(tr("Yeni PDF parolası UTF-8 olarak 127 baytı aşamaz."))


def document_extensions(operation: str) -> frozenset[str]:
    if operation == "from-images":
        return SUPPORTED_EXTENSIONS
    if operation == "markdown":
        return MARKDOWN_FORMATS
    if operation == "word-pdf":
        return frozenset({".docx", ".doc"})
    if operation == "caj-pdf":
        return CAJ_EXTENSIONS
    if operation == "ebook":
        return EBOOK_INPUTS
    return frozenset({".pdf"})


def _page_indices(selection: str, length: int) -> list[int]:
    if not length:
        raise PdfError(tr("PDF’de sayfa yok."))
    if not selection.strip():
        return list(range(length))
    chosen: dict[int, None] = {}
    for token in selection.split(","):
        matched = re.fullmatch(r"\s*([0-9]+)(?:\s*-\s*([0-9]+))?\s*", token)
        if not matched:
            raise PdfError(tr("Sayfaları 1-3, 5 gibi girin."))
        start = int(matched[1])
        end = int(matched[2]) if matched[2] else start
        if start < 1 or end < start or end > length:
            raise PdfError(tr("Sayfa numaraları 1 ve {length} arasında olmalı.", length=length))
        chosen.update(dict.fromkeys(range(start - 1, end)))
    return list(chosen)


def _check_cancel(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise PdfCancelled(tr("PDF işlemi durduruldu."))


def _save_compressed(document: pikepdf.Pdf, output: Path, report_save: Callable[[int], None]) -> None:
    document.save(output, object_stream_mode=pikepdf.ObjectStreamMode.generate, recompress_flate=True,
                  encryption=document.is_encrypted, progress=report_save)


def _merge(paths: list[Path], folder: Path, options: PdfOptions, cancelled, progress) -> list[Path]:
    output = folder / f"{paths[0].stem}-birlesik.pdf"
    assembly = 0.75 if options.compress_after_merge else 0.95
    with PdfWriter() as writer, ExitStack() as readers:
        for index, path in enumerate(paths):
            _check_cancel(cancelled)
            stream = readers.enter_context(path.open("rb"))
            reader = PdfReader(stream, password=options.password)
            if reader.get_fields():
                # Distinct namespaces prevent forms with the same field names from colliding.
                reader.add_form_topname(f"belge_{index + 1}")
            writer.append(reader)
            progress(assembly * (index + 1) / (len(paths) + 1))
        if not writer.pages:
            raise PdfError(tr("Seçilen belgelerde birleştirilecek sayfa bulunamadı."))
        writer.write(output)
    progress(assembly)
    if options.compress_after_merge:
        _check_cancel(cancelled)
        compressed = folder / ".sikistirilmis.pdf"

        def report_save(percent: int) -> None:
            _check_cancel(cancelled)
            progress(assembly + 0.24 * percent / 100)

        with pikepdf.Pdf.open(output) as document:
            _save_compressed(document, compressed, report_save)
        if compressed.stat().st_size < output.stat().st_size:
            compressed.replace(output)
    return [output]


def _images_to_pdf(paths: list[Path], output: Path, options: PdfOptions, cancelled, progress) -> None:
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    scale = 72 / options.dpi
    with PdfWriter() as writer:
        writer.add_metadata({"/Title": output.stem})
        for index, source in enumerate(paths):
            _check_cancel(cancelled)
            # A separate canvas prevents ReportLab from reusing images or alpha masks with
            # identical pixel bytes and different dimensions.
            with BytesIO() as buffer, warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with open_raster(source) as original:
                    if original.width * original.height > MAX_RENDER_PIXELS:
                        raise PdfError(tr("{name} 80 milyon pikseli aşıyor.", name=source.name))
                    with ImageOps.exif_transpose(original) as oriented, oriented.convert("RGBA") as image:
                        width, height = image.width * scale, image.height * scale
                        canvas = Canvas(buffer, pagesize=(width, height), pageCompression=1)
                        canvas.drawImage(ImageReader(image), 0, 0, width, height, mask="auto")
                        canvas.showPage()
                canvas.save()
                buffer.seek(0)
                writer.add_page(PdfReader(buffer).pages[0])
            progress((index + 1) / (len(paths) + 1))
        writer.write(output)


def _rewrite_pdf(source: Path, folder: Path, options: PdfOptions, cancelled, progress) -> list[Path]:
    operation = options.operation
    output = folder / f"{source.stem}-{_REWRITE_SUFFIXES[operation]}.pdf"

    def report_save(percent: int) -> None:
        _check_cancel(cancelled)
        progress(percent / 100)

    with pikepdf.Pdf.open(source, password=options.password or "") as document:
        if operation == "compress":
            _save_compressed(document, output, report_save)
        else:
            if operation == "decrypt" and not document.is_encrypted:
                raise PdfError(tr("Bu PDF zaten parolasız açılıyor."))
            if document.is_encrypted and not document.owner_password_matched and not document.allow.modify_other:
                raise PdfError(tr("Bu PDF’nin korumasını değiştirmek için belge sahibi parolası gerekir."))
            encryption = (
                pikepdf.Encryption(owner=options.new_password, user=options.new_password, R=6)
                if operation == "encrypt" else False
            )
            document.save(output, encryption=encryption, progress=report_save)
    if operation == "compress" and output.stat().st_size >= source.stat().st_size:
        raise PdfError(tr("Bu PDF kayıpsız sıkıştırmayla daha küçük bir boyuta indirilemedi."))
    return [output]


def _render(source: Path, folder: Path, options: PdfOptions, cancelled, progress) -> list[Path]:
    import pypdfium2

    outputs = []
    scale = options.dpi / 72
    with pypdfium2.PdfDocument(source, password=options.password) as document:
        indices = _page_indices(options.pages, len(document))
        for position, index in enumerate(indices):
            _check_cancel(cancelled)
            page = document[index]
            try:
                width, height = page.get_size()
                if math.ceil(width * scale) * math.ceil(height * scale) > MAX_RENDER_PIXELS:
                    raise PdfError(tr("{page}. sayfa seçilen DPI’da çok büyük. Daha düşük bir DPI seçin.", page=index + 1))
                bitmap = page.render(scale=scale, draw_annots=True)
                try:
                    output = folder / f"{source.stem}-sayfa-{index + 1:03d}.{options.operation}"
                    with bitmap.to_pil() as image:
                        if options.operation == "jpg":
                            with image.convert("RGB") as rgb:
                                rgb.save(output, quality=94, subsampling=0, dpi=(options.dpi,) * 2)
                        else:
                            image.save(output, dpi=(options.dpi,) * 2)
                finally:
                    bitmap.close()
            finally:
                page.close()
            outputs.append(output)
            progress((position + 1) / len(indices))
    return outputs


def _write_word(output: Path, pages: list[tuple[int, str]]) -> None:
    from docx import Document

    document = Document()
    for position, (_, text) in enumerate(pages):
        if position:
            document.add_page_break()
        for block in re.split(r"\n\s*\n", text):
            if block.strip():
                document.add_paragraph(block.strip())
    document.save(output)


def _xml_text(value: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", value)


def _write_excel(source: Path, output: Path, options: PdfOptions, cancelled, progress) -> None:
    import pdfplumber

    legacy = options.operation == "xls"
    if legacy:
        import xlwt

        workbook = xlwt.Workbook()
    else:
        from openpyxl import Workbook

        workbook = Workbook(write_only=True)
    sheet_count = 0
    with pdfplumber.open(source, password=options.password) as document:
        pages = _page_indices(options.pages, len(document.pages))
        for position, index in enumerate(pages):
            _check_cancel(cancelled)
            page = document.pages[index]
            tables = page.extract_tables()
            if not tables:
                lines = (page.extract_text() or "").splitlines()
                tables = [[[tr("Satır"), tr("Metin")], *[[str(i), line] for i, line in enumerate(lines, 1)]]]
            for table_index, table in enumerate(tables, 1):
                _check_cancel(cancelled)
                name = f"S{index + 1} T{table_index}"
                if legacy:
                    if len(table) > 65536 or max(map(len, table), default=0) > 256:
                        raise PdfError(tr("Tablo XLS sınırına sığmıyor. XLSX biçimini seçin."))
                    sheet = workbook.add_sheet(name)
                    for row, cells in enumerate(table):
                        for col, cell in enumerate(cells):
                            if cell is not None:
                                sheet.write(row, col, _xml_text(cell))
                else:
                    from openpyxl.cell import WriteOnlyCell

                    sheet = workbook.create_sheet(name)
                    for row in table:
                        cells = []
                        for value in row:
                            if value is None:
                                cells.append(None)
                                continue
                            cell = WriteOnlyCell(sheet, value=_xml_text(value))
                            cell.data_type = "s"  # Source text must never become a spreadsheet formula.
                            cells.append(cell)
                        sheet.append(cells)
                sheet_count += 1
            page.close()
            progress((position + 1) / (len(pages) + 1))
    if not sheet_count:
        raise PdfError(tr("Aktarılacak sayfa bulunamadı."))
    workbook.save(str(output))


def _export(source: Path, folder: Path, options: PdfOptions, cancelled, progress) -> list[Path]:
    operation = options.operation
    if operation in ("png", "jpg"):
        return _render(source, folder, options, cancelled, progress)
    if operation in ("xlsx", "xls"):
        output = folder / f"{source.stem}.{operation}"
        _write_excel(source, output, options, cancelled, progress)
        return [output]

    outputs = []
    pages = []
    with source.open("rb") as stream:
        reader = PdfReader(stream, password=options.password)
        indices = _page_indices(options.pages, len(reader.pages))
        for position, index in enumerate(indices):
            _check_cancel(cancelled)
            page = reader.pages[index]
            if operation == "split":
                output = folder / f"{source.stem}-sayfa-{index + 1:03d}.pdf"
                with PdfWriter() as writer:
                    writer.append(reader, pages=[index], import_outline=False)
                    writer.write(output)
                outputs.append(output)
            elif operation == "images":
                for image_index, asset in enumerate(page.images, 1):
                    _check_cancel(cancelled)
                    if asset.image is None:
                        continue
                    output = folder / f"{source.stem}-sayfa-{index + 1:03d}-gorsel-{image_index:02d}.jpg"
                    with Image.new("RGB", asset.image.size, "white") as rgb, asset.image.convert("RGBA") as rgba:
                        with rgba.getchannel("A") as alpha:
                            rgb.paste(rgba, mask=alpha)
                        rgb.save(output, quality=94, subsampling=0)
                    outputs.append(output)
            else:
                pages.append((index + 1, _xml_text(page.extract_text() or "")))
            progress((position + 1) / (len(indices) + 1))
    if operation in ("split", "images"):
        if not outputs:
            raise PdfError(tr("Seçili sayfalarda gömülü görsel bulunamadı."))
        return outputs
    if not any(text.strip() for _, text in pages):
        raise PdfError(tr("Seçili sayfalarda seçilebilir metin yok. Taranmış belgeler için sayfaları görsel olarak kaydedebilirsiniz."))
    output = folder / f"{source.stem}.{operation}"
    if operation == "txt":
        output.write_text("\n\f\n".join(text for _, text in pages), encoding="utf-8")
    elif operation == "html":
        escaped = "\n".join(
            f'<section aria-label="{html.escape(tr("Sayfa {index}", index=index))}"><pre>{html.escape(text)}</pre></section>'
            for index, text in pages
        )
        title = html.escape(source.stem)
        output.write_text(
            f'<!doctype html><html><head><meta charset="utf-8"><title>{title}</title>'
            '<style>body{margin:2rem auto;max-width:72ch;padding:0 1rem}pre{white-space:pre-wrap;font:inherit}'
            'section+section{border-top:1px solid #ccc;padding-top:1rem}</style></head>'
            f"<body>{escaped}</body></html>", encoding="utf-8",
        )
    else:
        intermediate = output.with_suffix(".docx")
        _write_word(intermediate, pages)
        if operation == "doc":
            export_word(intermediate, output, cancelled=cancelled)
    return [output]


def _publish_outputs(files: list[Path], destination: Path) -> list[Path]:
    if len(files) == 1:
        path = files[0]
        return [_publish(path, destination, path.stem, path.suffix)]

    published: dict[Path, os.stat_result] = {}
    try:
        for path in files:
            output = _publish(path, destination, path.stem, path.suffix)
            published[output] = output.lstat()
    except OSError as error:
        failed = []
        for output, identity in reversed(published.items()):
            try:
                if os.path.samestat(output.lstat(), identity):
                    output.unlink()
            except FileNotFoundError:
                continue
            except OSError:
                failed.append(str(output))
        if failed:
            remaining = "\n".join(failed)
            raise PdfError(tr("PDF çıktıları kaydedilemedi.\n{error}\nKaldırılamayan dosyalar:\n{remaining}", error=error, remaining=remaining)) from error
        raise
    return list(published)


def process_pdf(
    paths: list[Path], options: PdfOptions, *, cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[float], None] = lambda _: None,
) -> list[Path]:
    paths = [path.expanduser().resolve() for path in paths]
    operation = options.operation
    if operation == "merge" and len(paths) < 2:
        raise PdfError(tr("Birleştirmek için en az iki PDF seçin."))
    if not paths or (operation not in GROUPED_PDF_OPERATIONS and len(paths) != 1):
        raise PdfError(tr("Bu işlem için bir kaynak dosya seçin."))
    extensions = document_extensions(operation)
    if any(not path.is_file() or path.suffix.lower() not in extensions for path in paths):
        raise PdfError(tr("Kaynak dosya bulunamadı veya seçilen işleme uygun biçimde değil."))
    destination = options.output_dir.expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    _check_cancel(cancelled)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".formatlas-pdf-") as temporary:
        folder = Path(temporary)
        try:
            if operation == "merge":
                files = _merge(paths, folder, options, cancelled, progress)
            elif operation == "from-images":
                output = folder / f"{paths[0].stem}-gorseller.pdf"
                _images_to_pdf(paths, output, options, cancelled, progress)
                files = [output]
            elif operation in _REWRITE_SUFFIXES:
                files = _rewrite_pdf(paths[0], folder, options, cancelled, progress)
            elif operation == "markdown":
                output = folder / f"{paths[0].stem}.md"
                write_markdown(paths[0], output, password=options.password)
                files = [output]
            elif operation == "word-pdf":
                output = folder / f"{paths[0].stem}.pdf"
                export_word(paths[0], output, password=options.password, cancelled=cancelled)
                files = [output]
            elif operation == "caj-pdf":
                output = folder / f"{paths[0].stem}.pdf"
                export_caj(paths[0], output, cancelled=cancelled)
                files = [output]
            elif operation == "ebook":
                output = folder / f"{paths[0].stem}.{options.ebook.format}"
                write_ebook(paths[0], output, options.ebook, cancelled=cancelled, progress=progress)
                files = [output]
            else:
                files = _export(paths[0], folder, options, cancelled, progress)
        except pikepdf.PasswordError as error:
            raise PdfError(tr("PDF parolası eksik veya yanlış.")) from error
        except (OfficeCancelled, CajCancelled, EbookCancelled) as error:
            raise PdfCancelled(str(error)) from error
        except (MarkdownError, OfficeError, CajError, EbookError) as error:
            raise PdfError(str(error)) from error
        except (PyPdfError, PDFException, PdfiumError, pikepdf.PdfError, ValueError,
                Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
            raise PdfError(tr("PDF işlenemedi. {error}", error=error)) from error
        _check_cancel(cancelled)
        result = _publish_outputs(files, destination)
    progress(1.0)
    return result
