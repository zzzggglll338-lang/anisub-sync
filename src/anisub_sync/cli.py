"""Command-line interface for anisub-sync."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .core import (
    BilingualCue,
    MergeReport,
    check_cues,
    cues_from_transcript,
    load_transcript,
    merge_cues,
    parse_subtitles,
    render_ass,
    render_srt,
)


def _add_style_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--play-res-x", type=int, default=1920, help="ASS PlayResX (default 1920)")
    parser.add_argument("--play-res-y", type=int, default=1080, help="ASS PlayResY (default 1080)")
    parser.add_argument("--top-size", type=int, default=34, help="top line font size (default 34)")
    parser.add_argument(
        "--bottom-size", type=int, default=36, help="bottom line font size (default 36)"
    )
    parser.add_argument(
        "--top-colour", "--top-color", dest="top_colour", default="FFFFFF",
        help="top line colour RRGGBB (default FFFFFF white)",
    )
    parser.add_argument(
        "--bottom-colour", "--bottom-color", dest="bottom_colour", default="FFF2B2",
        help="bottom line colour RRGGBB (default FFF2B2 pale yellow)",
    )
    parser.add_argument("--margin-v", type=int, default=36, help="bottom margin (default 36)")
    parser.add_argument("--margin-lr", type=int, default=40, help="left/right margin (default 40)")
    parser.add_argument("--font", default="Noto Sans CJK JP", help="ASS font name")


def _add_output_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-o", "--output", required=True, help="output file (.ass or .srt)")
    parser.add_argument(
        "--format", choices=("ass", "srt", "both"), default=None,
        help="output format; default is inferred from the output extension. "
        "'both' writes .ass and .srt next to each other",
    )
    parser.add_argument(
        "--also-srt", action="store_true",
        help="also write a bilingual .srt next to the main output",
    )
    parser.add_argument("--min-duration", type=float, default=0.8,
                        help="minimum cue duration in seconds (default 0.8)")
    parser.add_argument("--max-gap", type=float, default=0.0,
                        help="merge adjacent cues separated by at most this gap (seconds)")
    _add_style_args(parser)


def _write_outputs(
    cues: list[BilingualCue], args: argparse.Namespace
) -> list[Path]:
    output = Path(args.output)
    fmt = args.format
    if fmt is None:
        fmt = "srt" if output.suffix.lower() == ".srt" else "ass"
    written: list[Path] = []

    def write_ass(path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            render_ass(
                cues,
                play_res_x=args.play_res_x,
                play_res_y=args.play_res_y,
                top_size=args.top_size,
                bottom_size=args.bottom_size,
                top_colour=args.top_colour,
                bottom_colour=args.bottom_colour,
                margin_v=args.margin_v,
                margin_lr=args.margin_lr,
                font=args.font,
            ),
            encoding="utf-8",
        )
        written.append(path)

    def write_srt(path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_srt(cues), encoding="utf-8")
        written.append(path)

    if fmt in ("ass", "both"):
        write_ass(output if output.suffix.lower() == ".ass" else output.with_suffix(".ass"))
    if fmt in ("srt", "both"):
        write_srt(output if output.suffix.lower() == ".srt" else output.with_suffix(".srt"))
    if args.also_srt and fmt == "ass":
        write_srt(output.with_suffix(".srt"))
    return written


def _print_report(report: MergeReport, written: list[Path]) -> None:
    print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    for path in written:
        print(f"wrote {path}")


def cmd_merge(args: argparse.Namespace) -> int:
    top = parse_subtitles(args.top)
    bottom = parse_subtitles(args.bottom)
    cues, report = merge_cues(
        top,
        bottom,
        offset=args.offset,
        auto_offset=args.auto_offset,
        min_duration=args.min_duration,
        max_gap=args.max_gap,
    )
    written = _write_outputs(cues, args)
    _print_report(report, written)
    return 0


def cmd_from_json(args: argparse.Namespace) -> int:
    data = load_transcript(args.input)
    cues, report = cues_from_transcript(
        data, min_duration=args.min_duration, max_gap=args.max_gap
    )
    written = _write_outputs(cues, args)
    _print_report(report, written)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    cues = parse_subtitles(args.input, keep_empty=True)
    issues = check_cues(
        cues,
        max_chars_per_second=args.max_cps,
        max_line_chars=args.max_line_chars,
    )
    print(f"{args.input}: {len(cues)} cue(s), {len(issues)} issue(s)")
    for issue in issues:
        print(f"  - {issue}")
    return 1 if issues else 0


def cmd_transcribe(args: argparse.Namespace) -> int:  # pragma: no cover - optional dep
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        print(
            "transcription is optional and not bundled: install the extra with\n"
            "  pip install 'anisub-sync[whisper]'\n"
            "then run your own Whisper pass and feed the JSON to `anisub-sync from-json`.",
            file=sys.stderr,
        )
        return 2
    print(
        "faster-whisper is installed, but built-in transcription is not "
        "implemented yet; export a transcript JSON and use `from-json`.",
        file=sys.stderr,
    )
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="anisub-sync",
        description="Bilingual subtitle sync for anime dialogue: time-overlap "
        "alignment, Whisper JSON conversion, bottom small-type ASS preset.",
    )
    parser.add_argument("--version", action="version", version=f"anisub-sync {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_merge = sub.add_parser(
        "merge", help="align top.srt + bottom.srt by time overlap into bilingual ASS/SRT"
    )
    p_merge.add_argument("top", help="top-line subtitle file (e.g. Japanese .srt)")
    p_merge.add_argument("bottom", help="bottom-line subtitle file (e.g. Chinese .srt)")
    p_merge.add_argument("--offset", type=float, default=0.0,
                         help="shift the bottom track by this many seconds")
    p_merge.add_argument("--auto-offset", action="store_true",
                         help="estimate the bottom offset from median start differences")
    _add_output_args(p_merge)
    p_merge.set_defaults(func=cmd_merge)

    p_json = sub.add_parser(
        "from-json", help="convert a Whisper-style transcript JSON to bilingual ASS/SRT"
    )
    p_json.add_argument("input", help="transcript JSON (segments with start/end/text)")
    _add_output_args(p_json)
    p_json.set_defaults(func=cmd_from_json)

    p_check = sub.add_parser(
        "check", help="check one SRT/ASS file for overlaps, order, speed and empty cues"
    )
    p_check.add_argument("input", help="subtitle file to check (.srt/.ass)")
    p_check.add_argument("--max-cps", type=float, default=20.0,
                         help="max reading speed in chars/second (default 20)")
    p_check.add_argument("--max-line-chars", type=int, default=42,
                         help="max characters per line (default 42)")
    p_check.set_defaults(func=cmd_check)

    p_tr = sub.add_parser(
        "transcribe", help="(optional) transcription via faster-whisper; see README"
    )
    p_tr.add_argument("input", nargs="?", help="audio/video file")
    p_tr.set_defaults(func=cmd_transcribe)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
