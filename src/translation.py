import logging
import os
import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from src.clients import TranslationClient, get_client
from src.formatting import format_group_output
from src.grouping import build_cue_info, build_groups
from src.parser import parse_srt
from src.text import clean_translation, strip_tags

_log = logging.getLogger("subset")


def _parse_numbered(response: str, expected: int) -> list[str]:
    lines = [line.strip() for line in response.strip().splitlines() if line.strip()]
    parts = [m.group(1) for line in lines if (m := re.match(r"^\d+[.)]\s*(.+)$", line))]
    if len(parts) == expected:
        return parts
    chunks = [re.sub(r"^\d+[.)]\s*", "", c.strip()) for c in re.split(r"\n{2,}", response.strip()) if c.strip()]
    return chunks if len(chunks) == expected else []


def _translate_one(text: str, client: TranslationClient) -> str:
    return clean_translation(client.translate(strip_tags(text)))


def _process_batch(batch: list[str], client: TranslationClient) -> dict[str, str]:
    batch_result: dict[str, str] = {}
    simple = [t for t in batch if "\n" not in t]
    multiline = [t for t in batch if "\n" in t]

    for text in multiline:
        batch_result[text] = _translate_one(text, client)

    if not simple:
        return batch_result

    if len(simple) == 1:
        batch_result[simple[0]] = _translate_one(simple[0], client)
    else:
        numbered = "\n".join(f"{i + 1}. {strip_tags(t)}" for i, t in enumerate(simple))
        parts = _parse_numbered(client.translate(numbered), len(simple))
        if len(parts) == len(simple):
            for text, translated in zip(simple, parts):
                batch_result[text] = clean_translation(translated)
        else:
            for text in simple:
                batch_result[text] = _translate_one(text, client)

    return batch_result


def translate_text_map(
    texts: list[str],
    client: TranslationClient,
    max_batch: int = 25,
    on_batch: Callable[[int, int], None] | None = None,
    max_workers: int = 4,
) -> dict[str, str]:
    unique = list(dict.fromkeys(texts))
    result: dict[str, str] = {}
    batches = [unique[i : i + max_batch] for i in range(0, len(unique), max_batch)]
    total = len(batches)
    completed = 0
    lock = threading.Lock()

    def run_batch(batch: list[str]) -> dict[str, str]:
        nonlocal completed
        batch_result = _process_batch(batch, client)
        with lock:
            completed += 1
            done = completed
        _log.debug("Batch %d/%d done", done, total)
        if on_batch:
            on_batch(done, total)
        return batch_result

    with ThreadPoolExecutor(max_workers=min(max_workers, total or 1)) as executor:
        for batch_result in executor.map(run_batch, batches):
            result.update(batch_result)

    return result


def translate_srt(
    input_file: str,
    output_file: str,
    target_lang: str = "ja",
    provider: str | None = None,
    model: str | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> None:
    load_dotenv()
    _provider = provider or os.getenv("TRANSLATOR_PROVIDER", "openai")
    client = get_client(_provider, target_lang, model or os.getenv("TRANSLATOR_MODEL"))

    cues = [build_cue_info(cue) for cue in parse_srt(input_file)]
    groups = build_groups(cues)
    translation_cache = translate_text_map([group.source_text for group in groups], client, on_batch=on_progress)

    def translate_fn(text: str) -> str:
        return _translate_one(text, client)

    output_lines: list[str] = []
    for group in groups:
        translated = translation_cache[group.source_text]
        formatted_segments = format_group_output(group, translated, translate_fn, translation_cache)
        for cue_info, lines in zip(group.cues, formatted_segments):
            output_lines.append(str(cue_info.cue.index))
            output_lines.append(cue_info.cue.timestamp)
            output_lines.extend(lines)
            output_lines.append("")

    Path(output_file).write_text("\n".join(output_lines), encoding="utf-8")
