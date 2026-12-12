"""Write privacy-clean JPEG and PNG copies without re-encoding image data."""

from dataclasses import dataclass
from collections.abc import Iterable
import mmap
from pathlib import Path
import re
import shutil
import struct
from tempfile import TemporaryDirectory
from typing import BinaryIO
from xml.etree import ElementTree

from PIL import Image, PngImagePlugin, UnidentifiedImageError

from .converter import _publish
from .i18n import N_, tr
from .svg import png_display_blocks

METADATA_EXTENSIONS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG"}
METADATA_OPTIONS = {
    "exif": N_("EXIF · GPS, kamera, çekim tarihi"),
    "xmp": N_("XMP"),
    "iptc": N_("IPTC / Photoshop"),
    "text": N_("Yorum ve metin"),
    "other": N_("Diğer gömülü bilgiler"),
    "icc": N_("ICC renk profili"),
    "orientation": N_("EXIF yön bilgisi"),
}
ALL_METADATA = frozenset(METADATA_OPTIONS)
APPEARANCE_METADATA = frozenset({"icc", "orientation"})
DEFAULT_METADATA = ALL_METADATA - APPEARANCE_METADATA
JPEG_START = b"\xff\xd8"
MARKER = re.compile(rb"\xff+([^\xff\x00])")
SCAN_END = re.compile(rb"\xff+([^\xff\x00\xd0-\xd7])")
SEGMENT_SIZE = struct.Struct(">H")
ICC_TAG = struct.Struct(">4sII")
ICC_MARKER = b"ICC_PROFILE\0"
EXIF_MARKER = b"Exif\0\0"
PNG_TEXT = frozenset({b"tEXt", b"zTXt", b"iTXt"})
XMP_ORIENTATION = "{http://ns.adobe.com/tiff/1.0/}Orientation"


class MetadataError(ValueError):
    pass


@dataclass(frozen=True)
class MetadataResult:
    destination: Path
    removed: tuple[str, ...]


def _xmp_orientation(image: Image.Image) -> int | None:
    packet = image.info.get("xmp") or image.info.get("XML:com.adobe.xmp")
    if not packet and isinstance(image, PngImagePlugin.PngImageFile):
        packet = image.text.get("XML:com.adobe.xmp")
    if not packet:
        return None
    try:
        root = ElementTree.fromstring(packet)
    except (ElementTree.ParseError, ValueError):
        return None
    for node in root.iter():
        value = node.get(XMP_ORIENTATION)
        if node.tag == XMP_ORIENTATION and value is None:
            value = node.text
        value = (value or "").strip()
        if len(value) == 1 and value in "12345678":
            return int(value)
    return None


def _current_orientation(image: Image.Image, source: Image.Exif, include_xmp: bool) -> int | None:
    orientation = source.get(274)
    if isinstance(orientation, int) and 1 <= orientation <= 8:
        return orientation
    return _xmp_orientation(image) if include_xmp else None


def _display_exif(source: Image.Exif, orientation: int | None, keep_color: bool) -> bytes:
    display = Image.Exif()
    if orientation is not None and orientation != 1:
        display[274] = orientation
    if keep_color and 34665 in source:
        colors = source.get_ifd(34665)
        color_space = colors.get(40961)
        if isinstance(color_space, int) and color_space in (1, 2, 65535):
            display[34665] = {40961: color_space}
            if 40965 in colors:
                index = source.get_ifd(40965).get(1)
                if index in ("R98", "R03"):
                    display[34665][40965] = {1: index}
    return display.tobytes() if display else b""


def _edit_exif_orientation(payload: bytes, orientation: int | None) -> bytes | None:
    # Change only IFD0. Other entries keep their original offsets, including vendor MakerNotes.
    tiff = bytearray(payload.removeprefix(EXIF_MARKER))
    if tiff[:4] == b"II*\0":
        order = "<"
    elif tiff[:4] == b"MM\0*":
        order = ">"
    else:
        raise MetadataError(tr("EXIF yön bilgisi bu yapıda ayrı olarak düzenlenemiyor."))
    start = struct.unpack_from(order + "I", tiff, 4)[0]
    count = struct.unpack_from(order + "H", tiff, start)[0]
    end = start + 2 + count * 12
    if start < 8 or end + 4 > len(tiff):
        raise MetadataError(tr("EXIF yön bilgisi okunamadı."))
    entries = [bytes(tiff[offset:offset + 12]) for offset in range(start + 2, end, 12)]
    tag = struct.pack(order + "H", 274)
    retained = [entry for entry in entries if entry[:2] != tag]
    if orientation is None:
        if len(retained) == len(entries):
            return None
        following = tiff[end:end + 4]
        compact = struct.pack(order + "H", len(retained)) + b"".join(retained) + following
        tiff[start:end + 4] = compact.ljust(end + 4 - start, b"\0")
    else:
        if len(retained) != len(entries):
            return None
        retained.append(struct.pack(order + "HHIH", 274, 3, 1, orientation) + b"\0\0")
        retained.sort(key=lambda entry: struct.unpack_from(order + "H", entry)[0])
        if len(tiff) % 2:
            tiff.append(0)
        struct.pack_into(order + "I", tiff, 4, len(tiff))
        tiff.extend(struct.pack(order + "H", len(retained)) + b"".join(retained) + tiff[end:end + 4])
    return EXIF_MARKER + bytes(tiff)


def _prepare_exif(image: Image.Image, remove: frozenset[str], removed: set[str]) -> bytes | None:
    if not remove & {"exif", "orientation", "xmp"}:
        return None
    if isinstance(image, PngImagePlugin.PngImageFile) and "exif" not in image.info:
        image.getexif()
    payload = image.info.get("exif")
    if payload is None and "Raw profile type exif" in image.info:
        payload = bytes.fromhex("".join(image.info["Raw profile type exif"].split("\n")[3:]))
    if "exif" in remove:
        source = Image.Exif()
        if payload:
            source.load(payload)
        orientation = _current_orientation(image, source, "xmp" in remove)
        if "orientation" in remove and orientation is not None:
            removed.add(tr("Görüntü yönü"))
            orientation = None
        return _display_exif(source, orientation, "icc" not in remove)
    if "orientation" in remove:
        updated = _edit_exif_orientation(payload, None) if payload else None
        if updated is not None:
            removed.add(tr("EXIF yön bilgisi"))
        return updated
    orientation = _xmp_orientation(image)
    if orientation is None:
        return None
    if payload:
        return _edit_exif_orientation(payload, orientation)
    return _display_exif(Image.Exif(), orientation, False)


def _display_icc(profile: bytes | None, removed: set[str]) -> bytes:
    if profile is None:
        return b""
    if len(profile) < 132 or profile[36:40] != b"acsp":
        raise MetadataError(tr("Renk profili eksik veya bozuk."))
    size = struct.unpack_from(">I", profile)[0]
    count = struct.unpack_from(">I", profile, 128)[0]
    table_end = 132 + count * ICC_TAG.size
    if not table_end <= size <= len(profile):
        raise MetadataError(tr("Renk profili eksik veya bozuk."))
    for index in range(count):
        _, offset, length = ICC_TAG.unpack_from(profile, 132 + index * ICC_TAG.size)
        if offset < table_end or offset + length > size:
            raise MetadataError(tr("Renk profili eksik veya bozuk."))
    if size != len(profile):
        removed.add(tr("Ek renk profili verisi"))
    return profile[:size]


def _clean_jpeg_application(
    marker: int, payload: bytes, remove: frozenset[str], removed: set[str], *, replace_exif: bool,
) -> bytes | None:
    if marker == 0xE0 and payload.startswith(b"JFIF\0"):
        if len(payload) < 14:
            raise MetadataError(tr("JPEG başlığı eksik veya bozuk."))
        if "other" in remove and (len(payload) > 14 or payload[12:14] != b"\0\0"):
            removed.add(tr("Gömülü önizleme"))
            return payload[:12] + b"\0\0"
        return payload
    if marker == 0xE2 and payload.startswith(b"MPF\0"):
        raise MetadataError(tr("Çok görüntülü veya HDR JPEG bu araçta desteklenmiyor."))
    if marker == 0xEB and payload.startswith(b"JP") and payload[12:16] != b"jumb":
        raise MetadataError(tr("Ek görüntü katmanı içeren JPEG XT bu araçta desteklenmiyor."))
    if marker == 0xEE and payload.startswith(b"Adobe"):
        if len(payload) < 12:
            raise MetadataError(tr("JPEG renk başlığı eksik veya bozuk."))
        if "other" in remove and len(payload) > 12:
            removed.add(tr("Ek JPEG bilgileri"))
            return payload[:12]
        return payload
    if marker == 0xE1 and payload.startswith(EXIF_MARKER):
        if "exif" in remove:
            removed.add("EXIF")
        return None if replace_exif else payload
    if marker == 0xE1 and payload.startswith((b"http://ns.adobe.com/xap/1.0/\0", b"http://ns.adobe.com/xmp/extension/\0")):
        group, description = "xmp", "XMP"
    elif marker == 0xED:
        group, description = "iptc", tr("IPTC / Photoshop bilgileri")
    elif marker == 0xFE:
        group, description = "text", tr("Yorum")
    else:
        group, description = "other", tr("Ek JPEG bilgileri")
    if group in remove:
        removed.add(description)
        return None
    return payload


def _write_jpeg_segment(target: BinaryIO, marker: int, payload: bytes) -> None:
    if len(payload) > 65533:
        raise MetadataError(tr("Düzenlenen JPEG metadata bölümü tek parçaya sığmıyor."))
    target.write(bytes((0xFF, marker)))
    target.write(SEGMENT_SIZE.pack(len(payload) + 2))
    target.write(payload)


def _write_jpeg_icc(target: BinaryIO, profile: bytes):
    packet_size = 65533 - len(ICC_MARKER) - 2
    packets = [profile[start:start + packet_size] for start in range(0, len(profile), packet_size)]
    for index, packet in enumerate(packets, 1):
        _write_jpeg_segment(target, 0xE2, ICC_MARKER + bytes((index, len(packets))) + packet)


def _clean_jpeg(
    source: BinaryIO, target: BinaryIO, exif: bytes | None, profile: bytes | None,
    remove: frozenset[str], removed: set[str],
) -> None:
    replace_exif = exif is not None
    with mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as data, memoryview(data) as raw:
        if data[:2] != JPEG_START:
            raise MetadataError(tr("Kaynak dosya geçerli bir JPEG olmalı."))
        target.write(JPEG_START)
        position = 2
        has_scan = False
        has_profile = False
        while True:
            match = MARKER.match(data, position)
            if match is None:
                raise MetadataError(tr("JPEG işaretçisi eksik veya bozuk."))
            marker = data[match.end() - 1]
            if marker == 0xD9:
                if not has_scan:
                    raise MetadataError(tr("JPEG görüntü verisi eksik."))
                target.write(raw[position:match.end()])
                if match.end() < len(data):
                    if "other" in remove:
                        removed.add(tr("Dosya sonu verisi"))
                    else:
                        target.write(raw[match.end():])
                return
            if marker == 0x01:
                target.write(raw[position:match.end()])
                position = match.end()
                continue
            if 0xD0 <= marker <= 0xD8 or match.end() + 2 > len(data):
                raise MetadataError(tr("JPEG işaretçisi eksik veya bozuk."))
            length = SEGMENT_SIZE.unpack_from(data, match.end())[0]
            end = match.end() + length
            if length < 2 or end > len(data):
                raise MetadataError(tr("JPEG bölümü eksik veya bozuk."))
            start = match.end() + 2
            if exif and not (marker == 0xE0 and data[start:min(start + 5, end)] == b"JFIF\0"):
                _write_jpeg_segment(target, 0xE1, exif)
                exif = b""
            if marker == 0xE2 and data[start:min(start + len(ICC_MARKER), end)] == ICC_MARKER:
                if "icc" in remove:
                    removed.add(tr("ICC renk profili"))
                elif profile is None:
                    target.write(raw[position:end])
                elif not profile:
                    raise MetadataError(tr("JPEG renk profili eksik veya bozuk."))
                elif not has_profile:
                    _write_jpeg_icc(target, profile)
                    has_profile = True
            elif 0xE0 <= marker <= 0xEF or marker == 0xFE:
                payload = _clean_jpeg_application(marker, data[start:end], remove, removed, replace_exif=replace_exif)
                if payload is not None:
                    _write_jpeg_segment(target, marker, payload)
            else:
                target.write(raw[position:end])
            position = end
            if marker == 0xDA:
                following = SCAN_END.search(data, position)
                if following is None:
                    raise MetadataError(tr("JPEG görüntü verisi eksik."))
                target.write(raw[position:following.start()])
                position = following.start()
                has_scan = True


def _png_metadata_kind(kind: bytes, prefix: bytes) -> tuple[str, str]:
    if kind == b"eXIf":
        return "exif", "EXIF"
    if kind == b"iCCP":
        return "icc", tr("ICC renk profili")
    if kind in PNG_TEXT:
        keyword = prefix.partition(b"\0")[0].lower()
        if keyword == b"raw profile type exif":
            return "exif", "EXIF"
        if keyword in (b"xml:com.adobe.xmp", b"raw profile type xmp"):
            return "xmp", "XMP"
        if keyword in (b"raw profile type iptc", b"raw profile type 8bim"):
            return "iptc", tr("IPTC / Photoshop bilgileri")
        if keyword in (b"raw profile type icc", b"raw profile type icm"):
            return "icc", tr("ICC renk profili")
        return "text", tr("PNG metin alanları")
    if kind == b"tIME":
        return "other", tr("Zaman bilgisi")
    return "other", tr("Ek PNG bilgileri")


def _clean_png(
    source: BinaryIO, target: BinaryIO, exif: bytes | None, profile: bytes | None,
    remove: frozenset[str], removed: set[str],
) -> None:
    def keep(kind: bytes, prefix: bytes) -> bool:
        group, description = _png_metadata_kind(kind, prefix)
        if group in remove:
            removed.add(description)
            return False
        return group != "exif" or exif is None

    for block in png_display_blocks(
        source, (exif or b"")[6:], clean_copy=True, icc_profile=profile, select_metadata=keep,
        profile_normalized=lambda: removed.add(tr("Renk profili kapsayıcısı")),
    ):
        target.write(block)
    if "other" in remove:
        if source.read(1):
            removed.add(tr("Dosya sonu verisi"))
    else:
        shutil.copyfileobj(source, target)


def clean_metadata(
    source: Path, destination: Path | None = None, *, remove: Iterable[str] = DEFAULT_METADATA,
) -> MetadataResult:
    selection = frozenset(remove)
    if not selection or not selection <= ALL_METADATA:
        raise MetadataError(tr("Temizlenecek metadata türlerinden en az birini seçin."))
    kind = METADATA_EXTENSIONS.get(source.suffix.casefold())
    if kind is None:
        raise MetadataError(tr("JPG, JPEG veya PNG dosyası seçin."))
    root = destination if destination is not None else source.parent / "Formatlas"
    removed: set[str] = set()
    try:
        with source.open("rb") as image_data:
            with Image.open(image_data, formats=(kind,)) as original:
                if original.format == "MPO":
                    raise MetadataError(tr("Çok görüntülü veya HDR JPEG bu araçta desteklenmiyor."))
                exif = _prepare_exif(original, selection, removed)
                profile = None
                if "other" in selection and "icc" not in selection:
                    profile = _display_icc(original.info.get("icc_profile"), removed)
            image_data.seek(0)
            root.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=root, prefix=".formatlas-metadata-") as directory:
                staged = Path(directory) / source.name
                with staged.open("wb") as target:
                    if kind == "JPEG":
                        _clean_jpeg(image_data, target, exif, profile, selection, removed)
                    else:
                        _clean_png(image_data, target, exif, profile, selection, removed)
                with Image.open(staged, formats=(kind,)) as cleaned:
                    for frame in range(getattr(cleaned, "n_frames", 1)):
                        cleaned.seek(frame)
                        cleaned.load()
                output = _publish(staged, root, tr("{stem}-temiz", stem=source.stem), source.suffix)
    except MetadataError:
        raise
    except UnidentifiedImageError as error:
        raise MetadataError(tr("Dosya geçerli bir {kind} olarak açılamadı.", kind=kind)) from error
    except PermissionError as error:
        raise MetadataError(tr("Kaynak dosya veya çıktı klasörü için erişim izni yok.")) from error
    except Image.DecompressionBombError as error:
        raise MetadataError(tr("Görüntü güvenli işleme sınırından daha büyük.")) from error
    except FileNotFoundError as error:
        raise MetadataError(tr("Kaynak dosya veya çıktı klasörü bulunamadı.")) from error
    except ValueError as error:
        raise MetadataError(str(error)) from error
    except (OSError, SyntaxError, struct.error, EOFError, IndexError, TypeError) as error:
        raise MetadataError(tr("Dosya okunamadı veya temiz kopya kaydedilemedi.")) from error
    return MetadataResult(output, tuple(sorted(removed)))
