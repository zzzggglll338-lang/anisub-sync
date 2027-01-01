# Contributing / 参与贡献

Thanks for helping improve anisub-sync. The core is standard-library-only
Python (3.10+), and keeping it that way is a design goal: please do not add
runtime dependencies without discussing it in an issue first.

谢谢你帮忙改进 anisub-sync。核心只用 Python 标准库（3.10+），这是有意
保持的设计目标：新增运行时依赖前请先开 Issue 讨论。

## Development / 开发

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m anisub_sync merge examples/top.ja.srt examples/bottom.zh.srt -o /tmp/out.ass --also-srt
```

## Guidelines / 约定

- Add or update a unit test for every behaviour change.
  每次行为变更都要新增或更新单元测试。
- Example subtitles must be invented lines. Do not commit copyrighted
  dialogue or anyone's personal information.
  示例台词必须是自创的，不要提交受版权保护的原台词或个人信息。
- Keep the bilingual README and CHANGELOG in sync with user-facing changes.
  面向用户的变更请同步更新中英双语 README 和 CHANGELOG。
