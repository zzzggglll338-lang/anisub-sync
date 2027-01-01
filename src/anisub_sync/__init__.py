"""anisub-sync: bilingual subtitle sync for anime dialogue."""

from .core import (
    BilingualCue,
    Cue,
    MergeReport,
    check_cues,
    cues_from_transcript,
    estimate_offset,
    merge_cues,
    parse_ass,
    parse_srt,
    render_ass,
    render_srt,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "Cue",
    "BilingualCue",
    "MergeReport",
    "parse_srt",
    "parse_ass",
    "estimate_offset",
    "merge_cues",
    "cues_from_transcript",
    "render_ass",
    "render_srt",
    "check_cues",
]
