# Changelog

All notable changes to this project will be documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed

- ASS parsing now respects the field order declared on the `[Events]`
  `Format:` line instead of assuming the standard order.
- `from-json` report `bottom_count` now counts only translations that
  were actually kept, ignoring skipped segments.

### Added

- GitHub issue templates (bug report / feature request) and a
  bilingual CONTRIBUTING guide.

## [0.1.0] - 2027-01-01

### Added

- `anisub-sync merge`: align two SRT tracks by time overlap (one-to-many
  in both directions), with `--offset`, `--auto-offset` (median start
  difference), `--min-duration` and `--max-gap`; unmatched cues are kept
  and reported instead of dropped.
- `anisub-sync from-json`: convert Whisper-style transcript JSON
  (`segments` with `start`/`end`/`text`, optional `translation`) into
  bilingual subtitles; segments without a translation keep the original
  line and are counted in the report.
- `anisub-sync check`: report overlaps, out-of-order cues, non-positive
  durations, empty cues, excessive reading speed and over-long lines;
  exits non-zero when problems are found.
- ASS output preset for anime dialogue: 1920x1080, bottom-centre, white
  34pt top line, pale-yellow bold 36pt bottom line, outline + shadow;
  sizes, colours and margins are configurable.
- Tolerant SRT parsing: BOM, CRLF/CR/LF, missing indices, multi-line
  text and HTML tag stripping.
- Standard-library-only core; optional `whisper` extra is a placeholder
  and is never imported by the core.
