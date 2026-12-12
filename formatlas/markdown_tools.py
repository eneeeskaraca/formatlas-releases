"""Local Markdown conversion for supported document formats."""

from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

import pikepdf

from .i18n import tr

MARKDOWN_FORMATS = frozenset({
    ".docx", ".pptx", ".xlsx", ".xls", ".pdf", ".htm", ".html", ".csv", ".txt", ".epub", ".ipynb",
})


class MarkdownError(Exception):
    """A document could not be converted to Markdown."""


def write_markdown(source: Path, output: Path, password: str | None = None) -> None:
    from markitdown import FileConversionException, MarkItDown, MarkItDownException, StreamInfo

    extension = source.suffix.lower()
    stream_info = StreamInfo(extension=extension, filename=source.name)
    try:
        converter = MarkItDown(enable_plugins=False)
        with ExitStack() as resources:
            input_path = source
            if extension == ".pdf":
                with pikepdf.Pdf.open(source, password=password or "") as document:
                    if document.is_encrypted:
                        folder = resources.enter_context(TemporaryDirectory(dir=output.parent, prefix=".formatlas-md-"))
                        input_path = Path(folder) / "unlocked.pdf"
                        document.save(input_path, encryption=False)
            try:
                result = converter.convert_local(str(input_path), stream_info=stream_info)
            except FileConversionException:
                if extension != ".docx":
                    raise
                # Some Word packages are readable directly by Mammoth but fail MarkItDown's preprocessing.
                import mammoth

                with source.open("rb") as stream:
                    html = mammoth.convert_to_html(stream, external_file_access=False).value
                result = converter.convert_stream(
                    BytesIO(html.encode("utf-8")), stream_info=StreamInfo(extension=".html", mimetype="text/html"),
                )
    except (MarkItDownException, BadZipFile, KeyError, OSError, ValueError) as error:
        raise MarkdownError(tr("{name} Markdown’a aktarılamadı. {error}", name=source.name, error=error)) from error
    content = result.markdown.rstrip()
    if not content:
        raise MarkdownError(tr("Belgede Markdown’a aktarılabilecek metin bulunamadı."))
    output.write_text(content + "\n", encoding="utf-8")
