"""Core logic for anisub-sync.

Everything here uses only the Python standard library.

The tool was born from making bilingual subtitles for anime dialogue:
Japanese on top, Chinese below, small type at the bottom of the frame,
timed to the spoken lines.  Its distinguishing choices are:

* alignment by *time overlap*, not by cue index, so one cue on one side
  can map to several cues on the other side;
* a repair/report pass for missing lines and overlapping cues instead of
  silently producing a broken file;
* a bottom-of-frame, small-type ASS preset tuned for two-line dialogue.
"""

from __future__ import annotations

import html
import json
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "Cue",
    "BilingualCue",
    "MergeReport",
    "parse_srt",
    "parse_ass",
    "parse_subtitles",
    "estimate_offset",
    "merge_cues",
    "cues_from_transcript",
    "repair_overlaps",
    "render_ass",
    "render_srt",
    "check_cues",
    "escape_ass_text",
    "format_ass_time",
    "format_srt_time",
]

MIN_GAP = 0.04  # seconds kept between consecutive output cues


@dataclass
class Cue:
    start: float
    end: float
    text: str


@dataclass
class BilingualCue:
    start: float
    end: float
    top: str = ""
    bottom: str = ""


@dataclass
class MergeReport:
    top_count: int = 0
    bottom_count: int = 0
    output_count: int = 0
    unmatched_top: int = 0
    unmatched_bottom: int = 0
    missing_translation: int = 0
    offset_applied: float = 0.0
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "top_count": self.top_count,
            "bottom_count": self.bottom_count,
            "output_count": self.output_count,
            "unmatched_top": self.unmatched_top,
            "unmatched_bottom": self.unmatched_bottom,
            "missing_translation": self.missing_translation,
            "offset_applied": round(self.offset_applied, 3),
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

_SRT_TIME_RE = re.compile(
    r"(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})\s*-->\s*"
    r"(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})"
)
_TAG_RE = re.compile(r"<[^>]+>")
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")


def _hms_to_seconds(h: str, m: str, s: str, frac: str) -> float:
    millis = int(frac.ljust(3, "0")[:3])
    return int(h) * 3600 + int(m) * 60 + int(s) + millis / 1000.0


def clean_text(raw: str) -> str:
    """Strip HTML tags / entities and normalise whitespace per line."""
    text = _TAG_RE.sub("", raw)
    text = html.unescape(text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def parse_srt(content: str, *, keep_empty: bool = False) -> list[Cue]:
    """Parse SRT text tolerantly.

    Handles a BOM, CRLF/CR/LF line endings, missing or non-numeric cue
    indices, multi-line cue text and inline HTML tags.
    """
    if content.startswith("\ufeff"):
        content = content.lstrip("\ufeff")
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    cues: list[Cue] = []
    for block in re.split(r"\n[ \t]*\n", content):
        lines = [line for line in block.split("\n")]
        time_idx = None
        match = None
        for i, line in enumerate(lines):
            match = _SRT_TIME_RE.search(line)
            if match:
                time_idx = i
                break
        if time_idx is None or match is None:
            continue
        start = _hms_to_seconds(*match.groups()[:4])
        end = _hms_to_seconds(*match.groups()[4:])
        text = clean_text("\n".join(lines[time_idx + 1 :]))
        if not text and not keep_empty:
            continue
        cues.append(Cue(start=start, end=end, text=text))
    return cues


def _parse_ass_time(value: str) -> float:
    parts = value.strip().split(":")
    if len(parts) != 3:
        raise ValueError(f"bad ASS timestamp: {value!r}")
    hours, minutes, seconds = parts
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def parse_ass(content: str, *, keep_empty: bool = False) -> list[Cue]:
    """Parse Dialogue lines from ASS/SSA text (enough for checking)."""
    if content.startswith("\ufeff"):
        content = content.lstrip("\ufeff")
    cues: list[Cue] = []
    in_events = False
    # ASS files declare their own field order on the Format line; the
    # standard order below is only a fallback when it is missing.
    format_fields = [
        "layer", "start", "end", "style", "name",
        "marginl", "marginr", "marginv", "effect", "text",
    ]
    for raw_line in content.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if line.lower().startswith("[events]"):
            in_events = True
            continue
        if line.startswith("[") and line.endswith("]"):
            in_events = False
            continue
        if not in_events:
            continue
        if line.lower().startswith("format:"):
            declared = [
                part.strip().lower()
                for part in line.split(":", 1)[1].split(",")
                if part.strip()
            ]
            if {"start", "end", "text"} <= set(declared):
                format_fields = declared
            continue
        if not line.lower().startswith("dialogue:"):
            continue
        payload = line.split(":", 1)[1].strip()
        fields = payload.split(",", len(format_fields) - 1)
        if len(fields) < len(format_fields):
            continue
        try:
            start = _parse_ass_time(fields[format_fields.index("start")])
            end = _parse_ass_time(fields[format_fields.index("end")])
        except ValueError:
            continue
        text = fields[format_fields.index("text")]
        text = _ASS_TAG_RE.sub("", text)
        text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
        text = clean_text(text)
        if not text and not keep_empty:
            continue
        cues.append(Cue(start=start, end=end, text=text))
    return cues


def parse_subtitles(path: str | Path, *, keep_empty: bool = False) -> list[Cue]:
    """Read a subtitle file, dispatching on its extension."""
    path = Path(path)
    content = path.read_text(encoding="utf-8-sig", errors="replace")
    if path.suffix.lower() in {".ass", ".ssa"}:
        return parse_ass(content, keep_empty=keep_empty)
    return parse_srt(content, keep_empty=keep_empty)


# ---------------------------------------------------------------------------
# Alignment / merging
# ---------------------------------------------------------------------------


def estimate_offset(top: list[Cue], bottom: list[Cue]) -> float:
    """Roughly estimate the bottom track's offset from the top track.

    For every top cue we take the bottom cue whose start is closest and
    collect ``top.start - bottom.start``; the median of those differences
    is a robust coarse estimate.  Returns 0.0 when either side is empty.
    """
    if not top or not bottom:
        return 0.0
    bottom_starts = sorted(cue.start for cue in bottom)
    diffs: list[float] = []
    for cue in top:
        nearest = min(bottom_starts, key=lambda s: abs(s - cue.start))
        diffs.append(cue.start - nearest)
    return float(statistics.median(diffs))


def _join_texts(texts: list[str]) -> str:
    out: list[str] = []
    for text in texts:
        text = text.strip()
        if text and (not out or out[-1] != text):
            out.append(text)
    return "\n".join(out)


def repair_overlaps(
    cues: list[BilingualCue], *, min_duration: float = 0.0, min_gap: float = MIN_GAP
) -> list[BilingualCue]:
    """Sort cues and guarantee non-overlapping, positive-duration output.

    A cue never starts before the previous cue ends plus ``min_gap``;
    if that would invert it, its end is pushed out to ``min_duration``
    (or a small floor) after its new start.
    """
    ordered = sorted(cues, key=lambda c: (c.start, c.end))
    floor = max(min_duration, 0.2)
    prev_end: float | None = None
    for cue in ordered:
        if cue.start < 0:
            cue.start = 0.0
        if prev_end is not None and cue.start < prev_end + min_gap:
            cue.start = prev_end + min_gap
        if cue.end < cue.start + floor:
            cue.end = cue.start + floor
        prev_end = cue.end
    return ordered


def _merge_adjacent(cues: list[BilingualCue], max_gap: float) -> list[BilingualCue]:
    if max_gap <= 0 or not cues:
        return cues
    merged: list[BilingualCue] = [cues[0]]
    for cue in cues[1:]:
        prev = merged[-1]
        if cue.start - prev.end <= max_gap:
            prev.end = max(prev.end, cue.end)
            prev.top = _join_texts([prev.top, cue.top])
            prev.bottom = _join_texts([prev.bottom, cue.bottom])
        else:
            merged.append(cue)
    return merged


def merge_cues(
    top: list[Cue],
    bottom: list[Cue],
    *,
    offset: float = 0.0,
    auto_offset: bool = False,
    min_duration: float = 0.8,
    max_gap: float = 0.0,
) -> tuple[list[BilingualCue], MergeReport]:
    """Align two subtitle tracks by time overlap.

    Cues whose intervals overlap (transitively) form one bilingual cue,
    so one top cue can absorb several bottom cues and vice versa.
    Unmatched cues are kept as single-language lines and counted in the
    report instead of being dropped.
    """
    report = MergeReport(top_count=len(top), bottom_count=len(bottom))

    applied = offset
    if auto_offset:
        estimated = estimate_offset(top, bottom)
        applied += estimated
        report.notes.append(f"auto-offset estimated {estimated:+.3f}s (median start diff)")
    report.offset_applied = applied

    shifted_bottom = [
        Cue(start=max(0.0, cue.start + applied), end=max(0.0, cue.end + applied), text=cue.text)
        for cue in bottom
    ]

    tagged: list[tuple[float, float, str, str]] = []
    for cue in top:
        tagged.append((cue.start, cue.end, "top", cue.text))
    for cue in shifted_bottom:
        tagged.append((cue.start, cue.end, "bottom", cue.text))
    tagged.sort(key=lambda item: (item[0], item[1]))

    groups: list[list[tuple[float, float, str, str]]] = []
    group_end = float("-inf")
    for item in tagged:
        if groups and item[0] < group_end:
            groups[-1].append(item)
            group_end = max(group_end, item[1])
        else:
            groups.append([item])
            group_end = item[1]

    cues: list[BilingualCue] = []
    for group in groups:
        tops = [text for _, _, side, text in group if side == "top"]
        bottoms = [text for _, _, side, text in group if side == "bottom"]
        if tops and not bottoms:
            report.unmatched_top += len(tops)
        if bottoms and not tops:
            report.unmatched_bottom += len(bottoms)
        cues.append(
            BilingualCue(
                start=min(item[0] for item in group),
                end=max(item[1] for item in group),
                top=_join_texts(tops),
                bottom=_join_texts(bottoms),
            )
        )

    cues = _merge_adjacent(cues, max_gap)
    cues = repair_overlaps(cues, min_duration=min_duration)
    report.output_count = len(cues)
    if report.unmatched_top:
        report.notes.append(f"{report.unmatched_top} top cue(s) had no overlapping bottom cue")
    if report.unmatched_bottom:
        report.notes.append(
            f"{report.unmatched_bottom} bottom cue(s) had no overlapping top cue"
        )
    return cues, report


def cues_from_transcript(
    data,
    *,
    min_duration: float = 0.8,
    max_gap: float = 0.0,
) -> tuple[list[BilingualCue], MergeReport]:
    """Build bilingual cues from Whisper-style transcript JSON data.

    Accepts either ``{"segments": [...]}`` or a top-level list.  Each
    segment needs ``start``/``end``/``text`` and may carry a
    ``translation`` (also ``translated_text``/``zh``/``cn``).  Segments
    without a translation keep only the original line and are counted.
    """
    if isinstance(data, dict):
        segments = data.get("segments", [])
    elif isinstance(data, list):
        segments = data
    else:
        raise ValueError("transcript JSON must be an object with 'segments' or a list")
    if not isinstance(segments, list):
        raise ValueError("'segments' must be a list")

    report = MergeReport(top_count=len(segments))
    cues: list[BilingualCue] = []
    for seg in segments:
        if not isinstance(seg, dict):
            report.notes.append("skipped a non-object segment")
            continue
        try:
            start = float(seg["start"])
            end = float(seg["end"])
        except (KeyError, TypeError, ValueError):
            report.notes.append("skipped a segment without numeric start/end")
            continue
        text = clean_text(str(seg.get("text", "")))
        translation = ""
        for key in ("translation", "translated_text", "zh", "cn"):
            value = seg.get(key)
            if value:
                translation = clean_text(str(value))
                break
        if text and not translation:
            report.missing_translation += 1
        if not text and not translation:
            report.notes.append("skipped an empty segment")
            continue
        if translation:
            report.bottom_count += 1
        cues.append(BilingualCue(start=start, end=end, top=text, bottom=translation))

    cues = _merge_adjacent(sorted(cues, key=lambda c: c.start), max_gap)
    cues = repair_overlaps(cues, min_duration=min_duration)
    report.output_count = len(cues)
    if report.missing_translation:
        report.notes.append(
            f"{report.missing_translation} segment(s) had no translation; "
            "original line kept"
        )
    return cues, report


def load_transcript(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def format_srt_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    millis = int(round(seconds * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    centis = int(round(seconds * 100))
    hours, centis = divmod(centis, 360_000)
    minutes, centis = divmod(centis, 6_000)
    secs, centis = divmod(centis, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def escape_ass_text(text: str) -> str:
    """Escape ASS override-block characters and convert newlines."""
    text = text.replace("\\", "\\\\")
    text = text.replace("{", "\\{").replace("}", "\\}")
    return text.replace("\r\n", "\n").replace("\n", "\\N")


def _ass_colour(rgb_hex: str) -> str:
    """Convert RRGGBB to ASS &HAABBGGRR."""
    value = rgb_hex.strip().lstrip("#")
    if len(value) != 6:
        raise ValueError(f"colour must be RRGGBB hex, got {rgb_hex!r}")
    r, g, b = value[0:2], value[2:4], value[4:6]
    return f"&H00{b}{g}{r}".upper()


def render_ass(
    cues: list[BilingualCue],
    *,
    play_res_x: int = 1920,
    play_res_y: int = 1080,
    top_size: int = 34,
    bottom_size: int = 36,
    top_colour: str = "FFFFFF",
    bottom_colour: str = "FFF2B2",
    margin_v: int = 36,
    margin_lr: int = 40,
    font: str = "Noto Sans CJK JP",
) -> str:
    """Render bilingual cues as ASS with a bottom-centre small-type preset.

    Top line: white, regular.  Bottom line: pale yellow, bold.  Both get
    an outline and a soft shadow so they stay readable over bright frames
    without covering much of the picture.
    """
    top_c = _ass_colour(top_colour)
    bottom_c = _ass_colour(bottom_colour)
    outline = "&H00000000"
    shadow = "&H64000000"
    header = [
        "[Script Info]",
        "Title: anisub-sync bilingual subtitles",
        "ScriptType: v4.00+",
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Top,{font},{top_size},{top_c},{top_c},{outline},{shadow},"
        f"0,0,0,0,100,100,0,0,1,2,1,2,{margin_lr},{margin_lr},{margin_v},1",
        f"Style: Bottom,{font},{bottom_size},{bottom_c},{bottom_c},{outline},{shadow},"
        f"-1,0,0,0,100,100,0,0,1,2,1,2,{margin_lr},{margin_lr},{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    lines = list(header)
    for cue in cues:
        parts: list[str] = []
        if cue.top:
            parts.append("{\\rTop}" + escape_ass_text(cue.top))
        if cue.bottom:
            parts.append("{\\rBottom}" + escape_ass_text(cue.bottom))
        if not parts:
            continue
        text = "\\N".join(parts)
        lines.append(
            f"Dialogue: 0,{format_ass_time(cue.start)},{format_ass_time(cue.end)},"
            f"Top,,0,0,0,,{text}"
        )
    return "\n".join(lines) + "\n"


def render_srt(cues: list[BilingualCue]) -> str:
    blocks: list[str] = []
    for index, cue in enumerate(cues, start=1):
        text_lines = [line for line in (cue.top, cue.bottom) if line]
        if not text_lines:
            continue
        blocks.append(
            f"{index}\n{format_srt_time(cue.start)} --> {format_srt_time(cue.end)}\n"
            + "\n".join(text_lines)
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


# ---------------------------------------------------------------------------
# Checking
# ---------------------------------------------------------------------------


def check_cues(
    cues: list[Cue],
    *,
    max_chars_per_second: float = 20.0,
    max_line_chars: int = 42,
) -> list[str]:
    """Return a list of human-readable problems found in a subtitle track."""
    issues: list[str] = []
    prev: Cue | None = None
    for index, cue in enumerate(cues, start=1):
        duration = cue.end - cue.start
        if duration <= 0:
            issues.append(f"cue {index}: non-positive duration ({duration:.3f}s)")
        if not cue.text.strip():
            issues.append(f"cue {index}: empty text")
        if prev is not None:
            if cue.start < prev.start:
                issues.append(
                    f"cue {index}: out of order (starts {cue.start:.3f}s, "
                    f"previous starts {prev.start:.3f}s)"
                )
            elif cue.start < prev.end:
                issues.append(
                    f"cue {index}: overlaps previous cue "
                    f"(starts {cue.start:.3f}s, previous ends {prev.end:.3f}s)"
                )
        if duration > 0 and cue.text.strip():
            chars = len(cue.text.replace("\n", ""))
            cps = chars / duration
            if cps > max_chars_per_second:
                issues.append(
                    f"cue {index}: reading speed {cps:.1f} chars/s "
                    f"exceeds {max_chars_per_second:.1f} ({chars} chars in {duration:.2f}s)"
                )
            for line in cue.text.splitlines():
                if len(line) > max_line_chars:
                    issues.append(
                        f"cue {index}: line too long ({len(line)} chars > {max_line_chars})"
                    )
                    break
        prev = cue
    return issues
