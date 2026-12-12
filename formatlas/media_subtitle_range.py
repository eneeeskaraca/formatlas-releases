"""Keep subtitle cues intersecting a range and shift them to its zero point."""

import re
from pathlib import Path


_STAMP = r"(?:[0-9]+:)?[0-9]{2}:[0-9]{2}[.,][0-9]{3}"
_CUE = re.compile(rf"^({_STAMP})\s+-->\s+({_STAMP})(.*)$")


def _milliseconds(stamp: str) -> int:
    clock, fraction = stamp.strip().replace(",", ".").split(".", 1)
    seconds = 0
    for part in clock.split(":"):
        seconds = seconds * 60 + int(part)
    return seconds * 1000 + int(fraction.ljust(3, "0"))


def _shift(first: str, last: str, start: int, end: int | None) -> tuple[int, int]:
    left = max(start, _milliseconds(first))
    right = _milliseconds(last)
    if end is not None:
        right = min(end, right)
    return left - start, right - start


def _stamp(milliseconds: int, extension: str) -> str:
    if extension == ".ass":
        milliseconds = (milliseconds + 5) // 10 * 10
    seconds, remainder = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if extension == ".ass":
        return f"{hours}:{minutes:02d}:{seconds:02d}.{remainder // 10:02d}"
    separator = "," if extension == ".srt" else "."
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{remainder:03d}"


def _ass_cues(text: str, start: int, end: int | None) -> tuple[str, int]:
    lines = []
    count = 0
    for line in text.splitlines():
        if line.startswith(("Dialogue:", "Comment:")):
            parts = line.split(",", 3)
            if len(parts) == 4:
                left, right = _shift(parts[1], parts[2], start, end)
                if left >= right:
                    continue
                parts[1], parts[2] = _stamp(left, ".ass"), _stamp(right, ".ass")
                if parts[1] == parts[2]:
                    continue
                line = ",".join(parts)
                count += line.startswith("Dialogue:")
        lines.append(line)
    return "\n".join(lines) + "\n", count


def _blocks(text: str, start: int, end: int | None, extension: str) -> tuple[str, int]:
    result = []
    count = 0
    for block in re.split(r"\n[ \t]*\n", text.strip()):
        lines = block.splitlines()
        match = None
        for index, line in enumerate(lines[:2]):
            if match := _CUE.match(line):
                break
        if not match:
            if extension == ".vtt" and block:
                result.append(block)
            continue
        left, right = _shift(match[1], match[2], start, end)
        if left >= right:
            continue
        count += 1
        interval = f"{_stamp(left, extension)} --> {_stamp(right, extension)}{match[3]}"
        prefix = [str(count)] if extension == ".srt" else lines[:index]
        result.append("\n".join([*prefix, interval, *lines[index + 1:]]))
    return "\n\n".join(result) + "\n", count


def clip_text_subtitles(path: Path, start: float, end: float | None) -> bool:
    text = path.read_text(encoding="utf-8-sig")
    first = round(start * 1000)
    last = round(end * 1000) if end is not None else None
    if path.suffix == ".ass":
        clipped, count = _ass_cues(text, first, last)
    else:
        clipped, count = _blocks(text, first, last, path.suffix)
    if count:
        path.write_text(clipped, encoding="utf-8", newline="\n")
    return bool(count)
