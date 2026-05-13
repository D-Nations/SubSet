from pathlib import Path

from deep_translator import GoogleTranslator
from tqdm import tqdm

from .formatting import format_group_output
from .grouping import build_cue_info, build_groups
from .models import PACK_SEPARATOR
from .parser import parse_srt
from .proper_nouns import protect, restore
from .text import clean_translation, strip_tags


def _translate_one(text: str, translator: GoogleTranslator) -> str:
    plain = strip_tags(text)
    protected, words = protect(plain)
    result = clean_translation(translator.translate(protected))
    return restore(result, words)


def translate_text_map(
    texts: list[str],
    translator: GoogleTranslator,
    max_chunk_chars: int = 1600,
) -> dict[str, str]:
    unique_texts = list(dict.fromkeys(texts))

    # Protect proper nouns before packing; track per-text word lists
    protected_texts: list[str] = []
    pn_words: list[list[str]] = []
    for text in unique_texts:
        protected, words = protect(strip_tags(text))
        protected_texts.append(protected)
        pn_words.append(words)

    # Build chunks by index into unique_texts
    chunk_groups: list[list[int]] = []
    current: list[int] = []
    current_length = 0

    for i, protected in enumerate(protected_texts):
        extra = len(protected) + (len(PACK_SEPARATOR) if current else 0)
        if current and current_length + extra > max_chunk_chars:
            chunk_groups.append(current)
            current = [i]
            current_length = len(protected)
        else:
            if current:
                current_length += len(PACK_SEPARATOR)
            current.append(i)
            current_length += len(protected)

    if current:
        chunk_groups.append(current)

    translated_map: dict[str, str] = {}

    for indices in tqdm(chunk_groups, desc="Translating subtitle groups"):
        chunk = [protected_texts[i] for i in indices]
        packed = f" {PACK_SEPARATOR} ".join(chunk)
        translated = translator.translate(packed)
        parts = [clean_translation(p) for p in translated.split(PACK_SEPARATOR)]

        if len(parts) != len(indices):
            parts = [clean_translation(translator.translate(protected_texts[i])) for i in indices]

        for idx, part in zip(indices, parts):
            translated_map[unique_texts[idx]] = restore(part, pn_words[idx])

    return translated_map


def translate_srt(
    input_file: str,
    output_file: str,
    target_lang: str = "ja",
) -> None:
    cues = [build_cue_info(cue) for cue in parse_srt(input_file)]
    groups = build_groups(cues)
    translator = GoogleTranslator(source="en", target=target_lang)
    translation_cache = translate_text_map([group.source_text for group in groups], translator)

    def translate_fn(text: str) -> str:
        return _translate_one(text, translator)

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
