import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from anisub_sync.core import (  # noqa: E402
    BilingualCue,
    Cue,
    check_cues,
    cues_from_transcript,
    escape_ass_text,
    estimate_offset,
    merge_cues,
    parse_ass,
    parse_srt,
    render_ass,
    render_srt,
    repair_overlaps,
)

ROOT = Path(__file__).resolve().parents[1]


class TestParseSrt(unittest.TestCase):
    def test_bom_crlf_and_html_tags(self):
        content = (
            "\ufeff1\r\n00:00:01,000 --> 00:00:02,500\r\n"
            "<i>こんにちは</i> &amp; 世界\r\n\r\n"
            "2\r\n00:00:03,000 --> 00:00:04,000\r\n二行目\r\n続き\r\n"
        )
        cues = parse_srt(content)
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0].text, "こんにちは & 世界")
        self.assertAlmostEqual(cues[0].end, 2.5)
        self.assertEqual(cues[1].text, "二行目\n続き")

    def test_missing_index_and_dot_millis(self):
        content = "00:00:01.500 --> 00:00:02.000\n番号なし\n\n"
        cues = parse_srt(content)
        self.assertEqual(len(cues), 1)
        self.assertAlmostEqual(cues[0].start, 1.5)

    def test_empty_cue_skipped_unless_kept(self):
        content = "1\n00:00:01,000 --> 00:00:02,000\n\n2\n00:00:03,000 --> 00:00:04,000\n有\n"
        self.assertEqual(len(parse_srt(content)), 1)
        self.assertEqual(len(parse_srt(content, keep_empty=True)), 2)


class TestMerge(unittest.TestCase):
    def test_one_top_many_bottom(self):
        top = [Cue(0.0, 4.0, "長い台詞です。")]
        bottom = [Cue(0.1, 2.0, "第一句。"), Cue(2.1, 3.9, "第二句。")]
        cues, report = merge_cues(top, bottom)
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].top, "長い台詞です。")
        self.assertEqual(cues[0].bottom, "第一句。\n第二句。")
        self.assertEqual(report.unmatched_top, 0)
        self.assertEqual(report.unmatched_bottom, 0)

    def test_many_top_one_bottom(self):
        top = [Cue(0.0, 2.0, "あ。"), Cue(2.0, 4.0, "い。")]
        bottom = [Cue(0.0, 4.0, "合并的一句。")]
        cues, _ = merge_cues(top, bottom)
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].top, "あ。\nい。")
        self.assertEqual(cues[0].bottom, "合并的一句。")

    def test_unmatched_kept_and_counted(self):
        top = [Cue(0.0, 2.0, "上だけ。"), Cue(5.0, 7.0, "両方。")]
        bottom = [Cue(5.1, 6.9, "两边都有。"), Cue(10.0, 12.0, "只有下。")]
        cues, report = merge_cues(top, bottom)
        self.assertEqual(len(cues), 3)
        self.assertEqual(report.unmatched_top, 1)
        self.assertEqual(report.unmatched_bottom, 1)
        self.assertEqual(cues[0].bottom, "")
        self.assertEqual(cues[-1].top, "")

    def test_manual_offset(self):
        top = [Cue(10.0, 12.0, "上。")]
        bottom = [Cue(8.0, 9.9, "下。")]
        cues, report = merge_cues(top, bottom, offset=2.0)
        self.assertEqual(len(cues), 1)
        self.assertEqual(report.offset_applied, 2.0)
        self.assertEqual(cues[0].bottom, "下。")

    def test_auto_offset_median(self):
        top = [Cue(10.0, 12.0, "一。"), Cue(20.0, 22.0, "二。"), Cue(30.0, 32.0, "三。")]
        bottom = [Cue(8.0, 9.9, "一。"), Cue(18.1, 19.9, "二。"), Cue(27.9, 29.9, "三。")]
        self.assertAlmostEqual(estimate_offset(top, bottom), 2.0, places=6)
        cues, report = merge_cues(top, bottom, auto_offset=True)
        self.assertEqual(len(cues), 3)
        self.assertTrue(all(c.top and c.bottom for c in cues))
        self.assertAlmostEqual(report.offset_applied, 2.0, places=6)

    def test_max_gap_merges_adjacent(self):
        top = [Cue(0.0, 2.0, "前。"), Cue(2.3, 4.0, "後。")]
        bottom = [Cue(0.0, 2.0, "前。"), Cue(2.3, 4.0, "后。")]
        cues, _ = merge_cues(top, bottom, max_gap=0.5)
        self.assertEqual(len(cues), 1)
        self.assertIn("前。", cues[0].top)
        self.assertIn("後。", cues[0].top)

    def test_min_duration(self):
        cues, _ = merge_cues([Cue(0.0, 0.2, "短。")], [Cue(0.0, 0.2, "短。")],
                             min_duration=1.0)
        self.assertGreaterEqual(cues[0].end - cues[0].start, 1.0)


class TestRepair(unittest.TestCase):
    def test_overlap_repair(self):
        cues = [
            BilingualCue(0.0, 3.0, "一", "一"),
            BilingualCue(2.0, 4.0, "二", "二"),
            BilingualCue(3.5, 3.6, "三", "三"),
        ]
        fixed = repair_overlaps(cues, min_duration=0.8)
        for prev, cur in zip(fixed, fixed[1:]):
            self.assertGreaterEqual(cur.start, prev.end + 0.04 - 1e-9)
        for cue in fixed:
            self.assertGreater(cue.end, cue.start)


class TestFromJson(unittest.TestCase):
    def test_segments_with_and_without_translation(self):
        data = {
            "segments": [
                {"start": 0.0, "end": 2.0, "text": "おはよう。", "translation": "早上好。"},
                {"start": 2.5, "end": 4.0, "text": "行こう。"},
            ]
        }
        cues, report = cues_from_transcript(data)
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0].bottom, "早上好。")
        self.assertEqual(cues[1].bottom, "")
        self.assertEqual(report.missing_translation, 1)

    def test_top_level_list(self):
        cues, report = cues_from_transcript(
            [{"start": 0, "end": 1.5, "text": "あ。", "zh": "啊。"}]
        )
        self.assertEqual(cues[0].bottom, "啊。")
        self.assertEqual(report.missing_translation, 0)

    def test_bad_shape_raises(self):
        with self.assertRaises(ValueError):
            cues_from_transcript(42)

    def test_bottom_count_ignores_skipped_segments(self):
        data = {
            "segments": [
                {"start": 0.0, "end": 1.0, "text": "あ。", "translation": "啊。"},
                {"start": 1.5, "end": 2.5, "text": "い。"},
                {"start": "bad", "end": 3.0, "text": "う。", "translation": "呜。"},
                {"start": 3.5, "end": 4.5, "text": "", "translation": ""},
                "not-a-segment",
            ]
        }
        cues, report = cues_from_transcript(data)
        self.assertEqual(len(cues), 2)
        self.assertEqual(report.bottom_count, 1)
        self.assertEqual(report.missing_translation, 1)


class TestRender(unittest.TestCase):
    def test_ass_preset_and_escaping(self):
        cues = [BilingualCue(1.0, 3.5, "波括弧 {test} と \\ 記号", "花括号 {test} 与 \\ 符号")]
        ass = render_ass(cues)
        self.assertIn("PlayResX: 1920", ass)
        self.assertIn("PlayResY: 1080", ass)
        self.assertIn("Style: Top,", ass)
        self.assertIn(",34,", ass)
        self.assertIn("Style: Bottom,", ass)
        self.assertIn(",36,", ass)
        # pale yellow FFF2B2 -> ASS &H00B2F2FF
        self.assertIn("&H00B2F2FF", ass)
        self.assertIn("\\{test\\}", ass)
        self.assertIn("\\\\", ass)
        self.assertIn("{\\rTop}", ass)
        self.assertIn("{\\rBottom}", ass)
        self.assertIn("Dialogue: 0,0:00:01.00,0:00:03.50", ass)

    def test_escape_newlines(self):
        self.assertEqual(escape_ass_text("一行目\n二行目"), "一行目\\N二行目")

    def test_ass_round_trip_through_parser(self):
        cues = [BilingualCue(1.0, 3.0, "上の行", "下面一行")]
        parsed = parse_ass(render_ass(cues))
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].text, "上の行\n下面一行")

    def test_ass_parse_respects_declared_format_order(self):
        content = (
            "[Events]\n"
            "Format: Layer, Start, End, Style, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:03.00,Default,こんにちは、世界\n"
            "Comment: 0,0:00:04.00,0:00:05.00,Default,コメント\n"
        )
        parsed = parse_ass(content)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].text, "こんにちは、世界")
        self.assertAlmostEqual(parsed[0].start, 1.0)
        self.assertAlmostEqual(parsed[0].end, 3.0)

    def test_srt_render(self):
        srt = render_srt([BilingualCue(61.5, 63.0, "上", "下")])
        self.assertIn("00:01:01,500 --> 00:01:03,000", srt)
        self.assertIn("上\n下", srt)


class TestCheck(unittest.TestCase):
    def test_clean_track_has_no_issues(self):
        cues = [Cue(0.0, 2.0, "短い。"), Cue(2.5, 4.5, "次の台詞。")]
        self.assertEqual(check_cues(cues), [])

    def test_overlap_order_empty_and_speed(self):
        cues = [
            Cue(5.0, 7.0, "先。"),
            Cue(6.0, 8.0, "重なる。"),
            Cue(4.0, 4.5, ""),
            Cue(9.0, 9.5, "これはとても長い台詞で読み切れませんね本当に長いです"),
        ]
        issues = check_cues(cues)
        joined = "\n".join(issues)
        self.assertIn("overlaps", joined)
        self.assertIn("out of order", joined)
        self.assertIn("empty", joined)
        self.assertIn("chars/s", joined)


class TestCliExamples(unittest.TestCase):
    def run_cli(self, *argv: str) -> subprocess.CompletedProcess:
        env = {"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin:/usr/local/bin"}
        return subprocess.run(
            [sys.executable, "-m", "anisub_sync", *argv],
            capture_output=True, text=True, env=env, cwd=ROOT,
        )

    def test_merge_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.ass"
            result = self.run_cli(
                "merge", "examples/top.ja.srt", "examples/bottom.zh.srt",
                "-o", str(out), "--also-srt",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(out.exists())
            self.assertTrue(out.with_suffix(".srt").exists())
            report = json.loads(result.stdout.split("wrote")[0])
            self.assertEqual(report["output_count"], 4)

    def test_from_json_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.ass"
            result = self.run_cli("from-json", "examples/transcript.json", "-o", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout.split("wrote")[0])
            self.assertEqual(report["missing_translation"], 1)

    def test_check_example_ok_and_bad_file_fails(self):
        ok = self.run_cli("check", "examples/top.ja.srt")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.srt"
            bad.write_text(
                "1\n00:00:05,000 --> 00:00:07,000\n先。\n\n"
                "2\n00:00:06,000 --> 00:00:08,000\n重なる。\n",
                encoding="utf-8",
            )
            result = self.run_cli("check", str(bad))
            self.assertEqual(result.returncode, 1)
            self.assertIn("overlaps", result.stdout)


if __name__ == "__main__":
    unittest.main()
