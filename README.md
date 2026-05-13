# SubSet

SubSet is a small command-line tool for translating `.srt` subtitle files while keeping the original cue numbers and timing intact.

It is currently tuned for English source subtitles and Japanese output by default, but the target language can be changed with any language code supported by `deep-translator`'s Google Translate backend.

## Features

- Parses standard SRT blocks with cue index, timestamp, and subtitle text.
- Preserves cue numbering and timing in the generated subtitle file.
- Translates repeated subtitle text only once per run.
- Groups short subtitle fragments that look like one sentence before translating, then splits the translated result back across the original cues.
- Preserves full-cue italics written as `<i>...</i>`.
- Keeps speaker-style multi-line cues together when every source line starts with `-`.
- Protects likely proper nouns during translation and restores them afterward.
- Cleans spacing around Japanese punctuation and wraps longer translated lines.

## Requirements

- Python 3.14 or newer
- [`uv`](https://docs.astral.sh/uv/) for dependency management
- Internet access for the Google Translate requests made through `deep-translator`

## Installation

Clone the repository, then install the locked dependencies:

```powershell
git clone <repo-url>
cd SubSet
uv sync
```

## Usage

The default command reads `subs.srt` and writes `subs_ja.srt`:

```powershell
uv run python main.py
```

You can also provide explicit input and output files:

```powershell
uv run python main.py path\to\input.srt path\to\output.srt
```

Choose another target language with `--target-lang`:

```powershell
uv run python main.py subs.srt subs_es.srt --target-lang es
```

The module entry point works too:

```powershell
uv run python -m src.cli subs.srt subs_ja.srt --target-lang ja
```

Project packaging is currently disabled in `pyproject.toml`, so use one of the Python entry points above instead of `uv run subset`.

### CLI Options

```text
usage: main.py [-h] [--target-lang TARGET_LANG] [input_file] [output_file]
```

| Argument | Default | Description |
| --- | --- | --- |
| `input_file` | `subs.srt` | Source SRT file to translate. |
| `output_file` | `subs_ja.srt` | Destination SRT file to write. |
| `--target-lang` | `ja` | Target language code for translation. |

## Example

Given an input cue like:

```srt
1
00:00:01,000 --> 00:00:03,000
I thought we had more time.
```

SubSet writes the same cue index and timestamp, replacing only the subtitle text:

```srt
1
00:00:01,000 --> 00:00:03,000
もっと時間があると思っていた。
```

## How It Works

1. `src.parser` reads the input SRT file as UTF-8 or UTF-8 with BOM.
2. `src.grouping` identifies cues that can be translated together, especially subtitle fragments split across adjacent cues.
3. `src.proper_nouns` replaces likely proper nouns with temporary tokens before translation.
4. `src.translation` batches unique subtitle groups through `deep-translator`.
5. `src.formatting` splits grouped translations back across cues, reapplies full-cue italics, wraps long lines, and writes the output SRT.

## Limitations

- The source language is currently hard-coded to English.
- Mixed inline tags are not fully preserved. Full-cue italics are restored, but other embedded tags may be stripped during translation.
- Translation quality, rate limits, and availability depend on the Google Translate service used by `deep-translator`.
- The parser expects conventional SRT structure: cue index, timestamp, then at least one subtitle text line.

## Development

Run the type checker:

```powershell
uv run ty check
```

Run the formatter and linter:

```powershell
uv run ruff format
uv run ruff check
```

Run the pre-commit hooks manually:

```powershell
uv run prek run --all-files
```

## Project Layout

```text
SubSet/
|-- main.py              # Simple CLI entry point
|-- pyproject.toml       # Project metadata and tool configuration
|-- src/
|   |-- cli.py           # Argument parsing
|   |-- formatting.py    # Output splitting, wrapping, and styling
|   |-- grouping.py      # Cue grouping heuristics
|   |-- models.py        # Shared dataclasses and constants
|   |-- parser.py        # SRT parser
|   |-- proper_nouns.py  # Proper noun protection
|   |-- text.py          # Text cleanup helpers
|   `-- translation.py   # Translation orchestration
`-- uv.lock              # Locked dependency versions
```

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
