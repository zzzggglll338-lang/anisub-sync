# anisub-sync

面向动漫台词的双语字幕同步工具：日文在上、中文在下、底部小字号、与台词同步。
A bilingual subtitle sync tool for anime dialogue: original line on top,
translation below, small type at the bottom of the frame, timed to speech.

核心只用 Python 标准库，零依赖。/ The core uses only the Python standard
library — zero dependencies.

## 为什么做这个 / Why

现成的双语字幕合并工具（如 DualSub、BISS、duosubs 一类）大多按序号或
简单时间点配对，遇到一条原文对应两条译文、译文整体偏移几百毫秒、
缺行或重叠时就容易错位。这个工具源于实际制作日漫双语字幕的流程，
差异化定位是：

Existing bilingual-subtitle mergers (the DualSub / BISS / duosubs family)
mostly pair cues by index or nearest timestamp, which breaks when one
original line maps to two translated lines, when a track is shifted by a
few hundred milliseconds, or when lines are missing or overlapping.
anisub-sync grew out of actually producing bilingual anime subtitles,
and differs by:

- **按时间重叠对齐，不是按序号硬配**：一条 top 可对应多条 bottom，
  反之亦然，文本自动合并。
  **Time-overlap alignment, not index pairing**: one top cue can absorb
  several bottom cues and vice versa; texts are merged automatically.
- **Whisper 转写 JSON 直转双语**：`segments` 里的 `start/end/text`
  加可选 `translation` 直接生成双语 ASS/SRT；没有译文的段落保留原文
  并在报告里计数，不静默丢弃。
  **Whisper JSON straight to bilingual**: `segments` with
  `start/end/text` plus an optional `translation` become bilingual
  ASS/SRT; untranslated segments keep the original line and are counted
  in the report instead of being dropped silently.
- **缺行/重叠修复报告**：未对齐的条目保留为单语行并计数，输出自动
  修复重叠（后一条不早于前一条结束加最小间隔）。
  **Missing/overlap repair report**: unmatched cues are kept as
  single-language lines and counted; output overlaps are repaired so a
  cue never starts before the previous one ends (plus a small gap).
- **底部小字号 ASS 预设**：1920×1080，底部居中，上行白色 34 号、
  下行浅黄粗体 36 号，带描边和阴影，不挡画面。字号/颜色/边距可调。
  **Bottom small-type ASS preset**: 1920×1080, bottom-centre, white
  34pt top line, pale-yellow bold 36pt bottom line, outline + shadow,
  so subtitles stay readable without covering the picture. Sizes,
  colours and margins are configurable.

## 安装 / Install

```bash
git clone <this-repo>
cd anisub-sync
pip install .
# 或者不安装直接跑 / or run without installing:
PYTHONPATH=src python -m anisub_sync --help
```

需要 Python 3.10+。/ Requires Python 3.10+.

可选的转写支持（占位，核心不依赖）：/ Optional transcription extra
(placeholder; the core never imports it):

```bash
pip install ".[whisper]"   # faster-whisper
```

## 用法 / Usage

### merge：两条 SRT 按时间重叠对齐

```bash
anisub-sync merge examples/top.ja.srt examples/bottom.zh.srt -o out.ass --also-srt
```

常用参数 / Common options:

- `--offset 0.5`：把 bottom 轨整体偏移 0.5 秒（可为负）。
  Shift the bottom track by N seconds (may be negative).
- `--auto-offset`：用两轨起始时间差的中位数粗估偏移。
  Estimate the offset from the median start-time difference.
- `--min-duration 0.8`：输出条目最短时长（秒）。
  Minimum output cue duration in seconds.
- `--max-gap 0.3`：相邻条目间隔不超过该值时合并。
  Merge adjacent cues separated by at most this gap.
- `--format ass|srt|both`：输出格式，默认按扩展名推断。
  Output format; inferred from the extension by default.
- 样式：`--top-size --bottom-size --top-colour --bottom-colour
  --margin-v --margin-lr --play-res-x --play-res-y --font`。
  Styling options for the ASS preset.

命令会打印 JSON 报告（对齐数量、未对齐数量、实际偏移等）。
The command prints a JSON report (counts, unmatched cues, applied offset).

### from-json：Whisper 转写 JSON 转双语

```bash
anisub-sync from-json examples/transcript.json -o out.ass
```

输入格式 / Input format:

```json
{
  "segments": [
    {"start": 1.0, "end": 3.5, "text": "おはよう。", "translation": "早上好。"},
    {"start": 4.0, "end": 6.0, "text": "行こう。"}
  ]
}
```

也兼容顶层 list；译文字段可叫 `translation` / `translated_text` /
`zh` / `cn`。没有译文的段落只输出原文行，并在报告
`missing_translation` 里计数。
A top-level list also works; the translation field may be named
`translation`, `translated_text`, `zh` or `cn`. Segments without a
translation keep only the original line and are counted under
`missing_translation` in the report.

### check：检查单个字幕文件

```bash
anisub-sync check examples/top.ja.srt
```

检查重叠、倒序、非正时长、空行、阅读速度过快（默认 >20 字/秒）和
过长行（默认 >42 字）。有问题时退出码为 1，可放进 CI 或发布流程。
Checks overlaps, out-of-order cues, non-positive durations, empty cues,
excessive reading speed (default >20 chars/s) and over-long lines
(default >42 chars). Exits 1 when problems are found, so it can gate a
release pipeline.

## 示例 / Examples

`examples/` 里有一对自创的日中示例 SRT（台词为虚构）和一个
transcript.json 示例，可直接用上面的命令试跑。
`examples/` contains an invented Japanese/Chinese SRT pair and a
transcript.json sample you can run the commands above on.

## 路线图 / Roadmap

- [ ] 内置可选转写（faster-whisper），音频直达双语字幕
- [ ] 逐词时间戳（word timestamps）驱动的更细对齐
- [ ] ASS 样式预设包（不同分辨率/平台）
- [ ] 对齐质量评分与可疑配对提示
- [ ] WebVTT 输入/输出

- [ ] Built-in optional transcription (faster-whisper), audio to bilingual
- [ ] Word-timestamp-driven finer alignment
- [ ] ASS style preset packs (resolutions/platforms)
- [ ] Alignment quality scoring with suspicious-pair warnings
- [ ] WebVTT input/output

## 开发 / Development

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

## 许可证 / License

MIT，见 [LICENSE](LICENSE)。/ MIT, see [LICENSE](LICENSE).
