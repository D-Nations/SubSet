# SubSet

SubSet translates subtitle text while preserving SRT cue numbers, timestamps, and readable line breaks.

It can translate a single `.srt` file from the command line, or run a small Tk queue manager for batch processing video files. The video workflow extracts a text subtitle track with `ffmpeg`, translates it to a sidecar `.srt`, and can optionally remux that translated subtitle into a copy of the original container.

The translator is currently tuned for English source subtitles. Japanese is the default target, but any target language code accepted by the selected LLM provider can be used.

## Features

- Parses standard SRT blocks with cue index, timestamp, and subtitle text.
- Preserves cue numbering and timing in generated subtitle files.
- Groups short subtitle fragments that look like one sentence before translating, then splits the translated result back across the original cues.
- Sends all subtitle groups for a file in one structured JSON translation request when possible.
- Falls back to chunked requests if the whole-file request is too large or cannot be parsed.
- Accepts show, movie, episode, genre, notes, and glossary context for better names and domain terminology.
- Preserves full-cue italics written as `<i>...</i>`.
- Keeps speaker-style multi-line cues together when every source line starts with `-`.
- Cleans spacing around Japanese punctuation and wraps longer translated lines.
- Provides a queue GUI for batch video subtitle extraction and translation.
- Detects text subtitle streams in `.mkv` and `.mp4` files, including `subrip`, `ass`, `ssa`, `webvtt`, and `mov_text`.
- Can skip files that already contain the target subtitle language.
- Can skip SDH, hearing-impaired, closed-caption, commentary, and descriptive subtitle tracks.
- Can remux translated subtitles into a copied video container.

## Requirements

- Python 3.14 or newer
- [`uv`](https://docs.astral.sh/uv/) for dependency management
- An API key for at least one supported LLM provider
- `ffmpeg` and `ffprobe` on `PATH` for video extraction or remuxing

Install `ffmpeg` with one of these, or use the package manager for your platform:

```powershell
winget install Gyan.FFmpeg
choco install ffmpeg
```

## Installation

Clone the repository, install the locked dependencies, then create your local environment file:

```powershell
git clone <repo-url>
cd SubSet
uv sync
Copy-Item .env.example .env
```

Edit `.env` and set the provider you want to use:

```dotenv
TRANSLATOR_PROVIDER=openai
OPENAI_API_KEY=your-key-here
```

Supported providers:

| Provider | API key variable | Model override |
| --- | --- | --- |
| `openai` | `OPENAI_API_KEY` | `OPENAI_MODEL` or `TRANSLATOR_MODEL` |
| `anthropic` | `ANTHROPIC_API_KEY` | `ANTHROPIC_MODEL` or `TRANSLATOR_MODEL` |
| `gemini` | `GOOGLE_API_KEY` | `GEMINI_MODEL` or `TRANSLATOR_MODEL` |
| `groq` | `GROQ_API_KEY` | `GROQ_MODEL` or `TRANSLATOR_MODEL` |
| `grok` | `XAI_API_KEY` | `GROK_MODEL` or `TRANSLATOR_MODEL` |

`TRANSLATOR_MODEL` overrides the model for whichever provider is selected. Provider-specific model variables are used when `TRANSLATOR_MODEL` is not set.

## Usage

### Translate One SRT

Translate an existing subtitle file:

```powershell
uv run python main.py translate path\to\input.srt path\to\output.ja.srt
```

Choose another target language:

```powershell
uv run python main.py translate subs.srt subs.es.srt --target-lang es
```

Choose a provider or model for one run:

```powershell
uv run python main.py translate subs.srt subs.ja.srt --provider openai --model openai:gpt-4o
```

Add title, episode, genre, and terminology context:

```powershell
uv run python main.py translate subs.srt subs.ja.srt `
  --title "Example Show" `
  --content-type show `
  --genre "sci-fi mystery" `
  --episode "S01E03 - The Signal" `
  --glossary "Aster Gate = アスターゲート; Keep Nova as Nova"
```

You can also provide a JSON context file:

```json
{
  "title": "Example Show",
  "content_type": "show",
  "genre": "sci-fi mystery",
  "episode": "S01E03 - The Signal",
  "synopsis": "The crew traces a strange transmission to an abandoned relay station.",
  "notes": "Keep dialogue natural and concise.",
  "glossary": "Aster Gate = アスターゲート; Keep Nova as Nova"
}
```

```powershell
uv run python main.py translate subs.srt subs.ja.srt --context-file context.json
```

The module entry point works too:

```powershell
uv run python -m src.cli translate subs.srt subs.ja.srt --target-lang ja
```

Project packaging is currently disabled in `pyproject.toml`, so use one of the Python entry points above instead of `uv run subset`.

### Queue GUI

Open the queue manager:

```powershell
uv run python main.py gui
```

In the GUI:

1. Choose the target language.
2. Choose the source subtitle language used for stream selection.
3. Click `Context` and add title, type, genre, episode, synopsis, notes, or glossary details.
4. Click `Add Directory` and pick a folder containing `.mkv` or `.mp4` files.
5. Review or choose subtitle tracks when prompted.
6. Keep `Skip if target lang in container` enabled to avoid duplicate language tracks.
7. Keep `Skip SDH/HI/commentary tracks` enabled to prefer regular dialogue subtitle tracks.
8. Enable `Remux into container` when you want a copied video file with the translated subtitle added.
9. Click `Start Translation`.

For a video named `movie.mkv` and target language `ja`, SubSet writes `movie.ja.srt`. If remuxing is enabled, it also writes a copied container such as `movie.jpn.mkv`.

The GUI can save and load queue files as JSON.

### Run A Saved Queue

Run pending entries from a saved queue file without opening the GUI:

```powershell
uv run python main.py run-queue queue.json
```

If no queue file is provided, `queue.json` is used. Headless queue runs use the provider settings from `.env`.

### CLI Options

```text
usage: main.py [-h] {translate,gui,run-queue} ...
```

Translate command:

| Argument | Default | Description |
| --- | --- | --- |
| `input_file` | required | Source SRT file to translate. |
| `output_file` | required | Destination SRT file to write. |
| `--target-lang` | `ja` | Target language code for translation. |
| `--provider` | `.env` or `openai` | Provider name: `openai`, `anthropic`, `gemini`, `groq`, or `grok`. |
| `--model` | provider default | Provider model string passed through `pydantic-ai`. |
| `--context-file` | none | JSON context file, or plain-text notes file. |
| `--title` | none | Show or movie title. |
| `--content-type` | none | Content type, such as `show`, `movie`, `anime`, or `game`. |
| `--genre` | none | Genre context. |
| `--episode` | none | Episode title, number, or short description. |
| `--synopsis` | none | Show, movie, or episode synopsis. |
| `--notes` | none | Extra translation instructions. |
| `--glossary` | none | Names, terms, and preferred translations. |

Run-queue command:

| Argument | Default | Description |
| --- | --- | --- |
| `queue_file` | `queue.json` | Saved queue JSON file to run. |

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
3. `src.context` builds optional title, genre, episode, synopsis, notes, and glossary context.
4. `src.translation` sends subtitle groups as ID-preserving JSON through the configured `pydantic-ai` provider.
5. If the whole-file JSON request fails, `src.translation` falls back to smaller chunks and then individual groups as needed.
6. `src.formatting` splits grouped translations back across cues, reapplies full-cue italics, wraps long lines, and writes the output SRT.
7. For video sources, `src.extractor` uses `ffprobe` to inspect subtitle streams, `ffmpeg` to extract text subtitles, and optionally `ffmpeg` again to remux the translated subtitle into a copied container.

## Limitations

- The translation prompt currently assumes English source subtitles.
- Very large files may fall back from one whole-file translation request to chunked requests because of provider context or output limits.
- The queue directory scanner currently handles `.mkv` and `.mp4` video files.
- Video extraction only works with text subtitle codecs that `ffmpeg` can convert to SRT.
- Mixed inline tags are not fully preserved. Full-cue italics are restored, but other embedded tags may be stripped during translation.
- Translation quality, cost, rate limits, and availability depend on the selected provider and model.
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
|-- main.py              # CLI entry point
|-- pyproject.toml       # Project metadata and tool configuration
|-- src/
|   |-- cli.py           # Command parsing
|   |-- clients.py       # LLM provider client setup
|   |-- context.py       # Show, movie, episode, and glossary context
|   |-- constants.py     # Provider, ffmpeg, and format constants
|   |-- extractor.py     # ffprobe/ffmpeg subtitle extraction and remuxing
|   |-- formatting.py    # Output splitting, wrapping, and styling
|   |-- grouping.py      # Cue grouping heuristics
|   |-- gui.py           # Tk queue manager UI
|   |-- log.py           # Rotating log setup
|   |-- models.py        # Shared dataclasses and regex constants
|   |-- parser.py        # SRT parser
|   |-- queue_manager.py # Queue persistence and execution
|   |-- text.py          # Text cleanup helpers
|   `-- translation.py   # Translation orchestration
`-- uv.lock              # Locked dependency versions
```

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
