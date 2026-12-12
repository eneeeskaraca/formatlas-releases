"""Local HLS playlists and their MPEG-TS video segments."""

from pathlib import Path, PurePosixPath
import re

from .i18n import tr


HLS_FORMAT = "m3u8"
HLS_SEGMENT_SECONDS = 6.0
_LOCAL_HLS_FLAGS = ("-protocol_whitelist", "file", "-format_whitelist", "hls,mpegts")
_URI_CHARACTERS = re.compile(r'[\\:%?#<>"|\x00-\x1f]')
_PLAYLIST_TAGS = {
    "#EXTM3U", "#EXTINF", "#EXT-X-VERSION", "#EXT-X-TARGETDURATION", "#EXT-X-MEDIA-SEQUENCE",
    "#EXT-X-DISCONTINUITY-SEQUENCE", "#EXT-X-PLAYLIST-TYPE", "#EXT-X-INDEPENDENT-SEGMENTS",
    "#EXT-X-DISCONTINUITY", "#EXT-X-PROGRAM-DATE-TIME", "#EXT-X-BYTERANGE", "#EXT-X-ALLOW-CACHE",
    "#EXT-X-START", "#EXT-X-ENDLIST",
}


def hls_input_flags(path: Path) -> tuple[str, ...]:
    """Validate a local VOD playlist before FFmpeg can follow its references."""
    root = path.resolve().parent
    count = 0
    complete = False
    with path.open(encoding="utf-8-sig") as stream:
        if stream.readline().strip() != "#EXTM3U":
            raise ValueError(tr("Geçerli bir M3U8 oynatma listesi seçin."))
        for raw in stream:
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#"):
                tag = line.partition(":")[0]
                if tag.startswith("#EXT") and tag not in _PLAYLIST_TAGS:
                    raise ValueError(tr("Bu M3U8 listesi yerel MPEG-TS parçaları dışında bir kaynak içeriyor."))
                if tag == "#EXT-X-ENDLIST":
                    complete = True
                continue
            segment = PurePosixPath(line)
            if segment.is_absolute() or ".." in segment.parts or _URI_CHARACTERS.search(line) or segment.suffix.lower() != ".ts":
                raise ValueError(tr("M3U8 parçaları oynatma listesiyle aynı klasörde veya alt klasörlerinde olmalı."))
            resolved = root.joinpath(*segment.parts).resolve()
            if not resolved.is_relative_to(root) or not resolved.is_file() or not resolved.stat().st_size:
                raise ValueError(tr("M3U8 video parçası okunamadı ({name}).", name=segment.name))
            count += 1
    if not complete or not count:
        raise ValueError(tr("Oynatma listesi tamamlanmamış veya boş."))
    return _LOCAL_HLS_FLAGS


def hls_output_args(folder: Path, workdir: Path, seconds: float) -> list[str]:
    pattern = (folder / "segment%06d.ts").relative_to(workdir).as_posix()
    return [
        "-force_key_frames", f"expr:gte(t,n_forced*{seconds:g})",
        "-f", "hls", "-hls_playlist_type", "vod", "-hls_flags", "independent_segments",
        "-hls_time", f"{seconds:g}", "-hls_segment_filename", pattern,
    ]
