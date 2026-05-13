from collections.abc import Callable

from src.models import CueGroup
from src.text import clean_translation, strip_tags


def split_score(text: str, position: int) -> int:
    prev_char = text[position - 1]
    next_char = text[position]
    score = 0

    if prev_char in "、。！？…」』）】":
        score += 8
    elif prev_char in "はがをにでとへもやのねよか":
        score += 3
    elif prev_char in "っん":
        score += 1

    if next_char in "「『（【、。！？…」』）】":
        score -= 4

    if prev_char.isascii() and next_char.isascii():
        score -= 6

    return score


def split_text_by_weights(text: str, weights: list[int]) -> list[str]:
    text = clean_translation(text)
    if len(weights) == 1 or len(text) <= 1:
        return [text]

    total_weight = sum(weights)
    min_chunk = max(2, len(text) // (len(weights) * 4))
    cuts: list[int] = []

    for part_index in range(1, len(weights)):
        target = round(len(text) * sum(weights[:part_index]) / total_weight)
        lower_bound = cuts[-1] + min_chunk if cuts else min_chunk
        upper_bound = len(text) - min_chunk * (len(weights) - part_index)
        target = max(lower_bound, min(target, upper_bound))

        best_position = None
        best_rank = None

        search_start = max(lower_bound, target - 8)
        search_end = min(upper_bound, target + 8)
        for position in range(search_start, search_end + 1):
            if position <= 0 or position >= len(text):
                continue

            rank = (abs(position - target) - split_score(text, position), abs(position - target))
            if best_rank is None or rank < best_rank:
                best_rank = rank
                best_position = position

        if best_position is None:
            best_position = target

        cuts.append(best_position)

    segments: list[str] = []
    start = 0
    for cut in cuts + [len(text)]:
        segments.append(clean_translation(text[start:cut]))
        start = cut
    return segments


def wrap_lines(text: str, max_line_length: int = 20) -> list[str]:
    text = clean_translation(text)
    if not text:
        return [""]

    if "\n" in text:
        return [clean_translation(line) for line in text.splitlines() if line.strip()]

    if len(text) <= max_line_length:
        return [text]

    wrapped = split_text_by_weights(text, [1, 1])
    if len(wrapped) == 2 and all(line for line in wrapped):
        return wrapped

    return [text]


def apply_full_italic(lines: list[str]) -> list[str]:
    styled = lines.copy()
    styled[0] = f"<i>{styled[0]}"
    styled[-1] = f"{styled[-1]}</i>"
    return styled


def format_group_output(
    group: CueGroup, translated: str, translate_fn: Callable[[str], str], translation_cache: dict[str, str]
) -> list[list[str]]:
    translated = clean_translation(translated)

    if len(group.cues) == 1:
        lines = wrap_lines(translated)
        if group.style == "full_italic":
            lines = apply_full_italic(lines)
        return [lines]

    segments = split_text_by_weights(translated, group.weights)
    too_short = any(len(strip_tags(segment)) < 2 for segment in segments)

    if too_short:
        segments = []
        for cue in group.cues:
            if cue.source_text not in translation_cache:
                translation_cache[cue.source_text] = clean_translation(translate_fn(cue.source_text))
            segments.append(translation_cache[cue.source_text])

    formatted: list[list[str]] = []
    for segment in segments:
        lines = wrap_lines(segment)
        if group.style == "full_italic":
            lines = apply_full_italic(lines)
        formatted.append(lines)

    return formatted
