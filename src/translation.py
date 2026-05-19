import json
import logging
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.clients import TranslationClient, get_client
from src.constants import DEFAULT_TARGET_LANG
from src.formatting import format_group_output
from src.grouping import build_cue_info, build_groups
from src.models import CueGroup, TranslationContext
from src.parser import parse_srt
from src.settings import get_settings
from src.text import clean_translation, strip_tags

_log = logging.getLogger("subset")

_NEIGHBOR_CONTEXT = 5
_GLOSSARY_SAMPLE_MAX = 200
_MARKDOWN_FENCE_RE = re.compile(r"```")
_JSON_ARTIFACT_RE = re.compile(r"^\s*[{\[]")
_SRT_TAG_RE = re.compile(r"<(/?)([ibu])>", re.IGNORECASE)


class TranslationItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    translation: str

    @model_validator(mode="before")
    @classmethod
    def _support_common_translation_keys(cls, data: Any) -> Any:
        if isinstance(data, dict) and "translation" not in data:
            for key in ("translated_text", "translated", "text"):
                if key in data:
                    return {**data, "translation": data[key]}
        return data


class TranslationBatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    translations: list[TranslationItem]

    @model_validator(mode="before")
    @classmethod
    def _support_legacy_shapes(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "translations" in data:
                return data
            if "groups" in data:
                return {"translations": data["groups"]}
            numeric_items = [
                {"id": int(key), "translation": value} for key, value in data.items() if str(key).isdigit()
            ]
            if numeric_items:
                return {"translations": numeric_items}
        if isinstance(data, list):
            if all(isinstance(item, dict) for item in data):
                return {"translations": data}
            if all(isinstance(item, str) for item in data):
                return {"translations": [{"id": i, "translation": item} for i, item in enumerate(data)]}
        return data

    def as_dict(self, expected_ids: Sequence[int]) -> dict[int, str]:
        parsed = {item.id: clean_translation(item.translation) for item in self.translations}
        missing = set(expected_ids) - set(parsed)
        if missing:
            raise ValueError(f"LLM JSON missing translation ids: {sorted(missing)}")
        return {group_id: parsed[group_id] for group_id in expected_ids}


class QACorrectionBatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    corrections: list[TranslationItem] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _support_correction_list(cls, data: Any) -> Any:
        if isinstance(data, list):
            return {"corrections": data}
        return data

    def as_dict(self) -> dict[int, str]:
        return {item.id: clean_translation(item.translation) for item in self.corrections}


def _structured_output(client: TranslationClient, prompt: str, output_type: type[BaseModel]) -> BaseModel:
    if hasattr(client, "translate_structured"):
        return client.translate_structured(prompt, output_type)
    return output_type.model_validate(_parse_json_response(client.translate(prompt)))


def _translate_one(text: str, client: TranslationClient) -> str:
    return clean_translation(client.translate(strip_tags(text)))


def _strip_json_fence(response: str) -> str:
    text = response.strip()
    if not text.startswith("```"):
        return text

    lines = text.splitlines()
    if len(lines) >= 3 and lines[-1].strip() == "```":
        return "\n".join(lines[1:-1]).strip()
    return text


def _parse_json_response(response: str) -> Any:
    text = _strip_json_fence(response)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and start < end:
            return json.loads(text[start : end + 1])
        start = text.find("[")
        end = text.rfind("]")
        if start != -1 and end != -1 and start < end:
            return json.loads(text[start : end + 1])
        raise ValueError("LLM response was not valid JSON.") from exc


def _parse_group_translations(response: str, expected_ids: Sequence[int]) -> dict[int, str]:
    return TranslationBatch.model_validate(_parse_json_response(response)).as_dict(expected_ids)


def _validate_translations(groups: list[CueGroup], translations: dict[int, str]) -> None:
    missing = set(range(len(groups))) - set(translations.keys())
    if missing:
        raise ValueError(f"Translation missing for group IDs: {sorted(missing)}")

    for group_id, text in translations.items():
        if not text.strip():
            _log.warning("Group %d: empty translation", group_id)
            continue
        if _MARKDOWN_FENCE_RE.search(text):
            _log.warning("Group %d: Markdown fence artifact in translation", group_id)
        if _JSON_ARTIFACT_RE.match(text):
            _log.warning("Group %d: JSON artifact in translation", group_id)
        counts: dict[str, int] = {}
        for m in _SRT_TAG_RE.finditer(text):
            tag = m.group(2).lower()
            counts[tag] = counts.get(tag, 0) + (-1 if m.group(1) == "/" else 1)
        for tag, count in counts.items():
            if count != 0:
                _log.warning("Group %d: unbalanced <%s> tag (net %+d)", group_id, tag, count)


def _build_group_request(
    batch: Sequence[tuple[int, CueGroup]],
    context_before: Sequence[CueGroup] | None = None,
    context_after: Sequence[CueGroup] | None = None,
) -> str:
    payload: dict[str, Any] = {}
    if context_before:
        payload["context_before"] = [{"text": strip_tags(g.source_text)} for g in context_before]
    payload["groups"] = [{"id": group_id, "text": strip_tags(group.source_text)} for group_id, group in batch]
    if context_after:
        payload["context_after"] = [{"text": strip_tags(g.source_text)} for g in context_after]

    example = {"translations": [{"id": payload["groups"][0]["id"] if payload["groups"] else 0, "translation": "..."}]}
    return (
        "Translate each subtitle group in the input JSON.\n"
        "Return only valid JSON with this exact shape:\n"
        f"{json.dumps(example, ensure_ascii=False)}\n"
        "Rules:\n"
        "- Return exactly one translation for every input id.\n"
        "- Keep ids unchanged; do not merge, split, reorder, or omit groups.\n"
        "- Translate only the text value, not the id.\n"
        "- Preserve line breaks inside each text value.\n"
        "- Preserve leading speaker dashes such as '-'.\n"
        "- Keep proper nouns unchanged unless context or glossary indicates a localized form.\n"
        "- Items may be sentence fragments; treat them as part of a continuous conversation, not isolated strings.\n"
        "- Do not expand, paraphrase, or add explanatory text — subtitles must stay concise.\n"
        "- Preserve the exact meaning of negations, stop/continue commands, permissions, and warnings.\n"
        "- context_before and context_after (if present) are read-only surrounding subtitles — use them for context only, do not translate them.\n\n"
        "Input JSON:\n"
        f"{json.dumps(payload, ensure_ascii=False)}"
    )


def _translate_group_batch(
    batch: Sequence[tuple[int, CueGroup]],
    client: TranslationClient,
    context_before: Sequence[CueGroup] | None = None,
    context_after: Sequence[CueGroup] | None = None,
) -> dict[int, str]:
    expected_ids = [group_id for group_id, _group in batch]
    output = _structured_output(client, _build_group_request(batch, context_before, context_after), TranslationBatch)
    if not isinstance(output, TranslationBatch):
        raise TypeError("Structured translation output was not a TranslationBatch.")
    return output.as_dict(expected_ids)


def _translate_chunk_bisect(
    chunk: list[tuple[int, CueGroup]],
    client: TranslationClient,
    translations: dict[int, str],
    context_before: Sequence[CueGroup] | None = None,
    context_after: Sequence[CueGroup] | None = None,
) -> None:
    if not chunk:
        return
    try:
        translations.update(_translate_group_batch(chunk, client, context_before, context_after))
    except Exception as exc:
        if isinstance(exc, ValueError) and "missing translation ids" in str(exc):
            raise
        if len(chunk) == 1:
            group_id, group = chunk[0]
            _log.warning("Structured batch failed for single group %d, falling back: %s", group_id, exc)
            translations[group_id] = _translate_one(group.source_text, client)
            return
        mid = len(chunk) // 2
        _log.warning("Batch of %d failed, bisecting: %s", len(chunk), exc)
        left_after = [g for _, g in chunk[mid : mid + _NEIGHBOR_CONTEXT]]
        right_before = [g for _, g in chunk[max(0, mid - _NEIGHBOR_CONTEXT) : mid]]
        _translate_chunk_bisect(chunk[:mid], client, translations, context_before, left_after)
        _translate_chunk_bisect(chunk[mid:], client, translations, right_before, context_after)


def translate_groups(
    groups: list[CueGroup],
    client: TranslationClient,
    on_batch: Callable[[int, int], None] | None = None,
    batch_size: int = 100,
) -> list[str]:
    if not groups:
        return []

    all_groups = list(enumerate(groups))
    chunks = [all_groups[i : i + batch_size] for i in range(0, len(all_groups), batch_size)]
    translations: dict[int, str] = {}

    for i, chunk in enumerate(chunks):
        prev_groups = [g for _, g in chunks[i - 1][-_NEIGHBOR_CONTEXT:]] if i > 0 else None
        next_groups = [g for _, g in chunks[i + 1][:_NEIGHBOR_CONTEXT]] if i < len(chunks) - 1 else None
        _translate_chunk_bisect(chunk, client, translations, prev_groups, next_groups)
        if on_batch:
            on_batch(i + 1, len(chunks))

    _validate_translations(groups, translations)
    return [translations[group_id] for group_id in range(len(groups))]


def _build_qa_request(batch: list[tuple[int, str, str]]) -> str:
    payload = {
        "pairs": [
            {"id": group_id, "source": source, "translation": translated} for group_id, source, translated in batch
        ]
    }
    example = {"corrections": [{"id": 0, "translation": "corrected text here"}]}
    return (
        "Review the following source/translation subtitle pairs for faithfulness errors.\n"
        "Return a JSON object containing ONLY pairs that need correction.\n"
        "Fix only: clear omissions, opposite meaning, wrong polarity of negation or commands, "
        "inconsistent character names, or formatting artifacts.\n"
        "Do NOT change style, word choice, or phrasing unless the meaning is wrong.\n"
        'If no corrections are needed, return: {"corrections": []}\n'
        "Return only valid JSON with this exact shape:\n"
        f"{json.dumps(example, ensure_ascii=False)}\n\n"
        "Input JSON:\n"
        f"{json.dumps(payload, ensure_ascii=False)}"
    )


def _parse_qa_corrections(response: str) -> dict[int, str]:
    try:
        return QACorrectionBatch.model_validate(_parse_json_response(response)).as_dict()
    except ValueError, TypeError:
        return {}


def _qa_pass(
    groups: list[CueGroup],
    translated: list[str],
    client: TranslationClient,
    batch_size: int = 50,
) -> list[str]:
    result = list(translated)
    pairs = [(i, strip_tags(g.source_text), t) for i, (g, t) in enumerate(zip(groups, translated))]
    chunks = [pairs[i : i + batch_size] for i in range(0, len(pairs), batch_size)]
    corrections_total = 0
    for chunk in chunks:
        try:
            output = _structured_output(client, _build_qa_request(chunk), QACorrectionBatch)
            if not isinstance(output, QACorrectionBatch):
                raise TypeError("Structured QA output was not a QACorrectionBatch.")
            corrections = output.as_dict()
            for group_id, corrected in corrections.items():
                if 0 <= group_id < len(result):
                    result[group_id] = corrected
                    corrections_total += 1
        except Exception as exc:  # noqa: BLE001
            _log.warning("QA pass batch failed, skipping: %s", exc)
    if corrections_total:
        _log.info("QA pass applied %d correction(s)", corrections_total)
    return result


def _extract_glossary(groups: list[CueGroup], client: TranslationClient) -> str:
    if not groups:
        return ""
    step = max(1, len(groups) // _GLOSSARY_SAMPLE_MAX)
    sampled = [groups[i] for i in range(0, len(groups), step)][:_GLOSSARY_SAMPLE_MAX]
    source_lines = "\n".join(strip_tags(g.source_text) for g in sampled if g.source_text.strip())
    prompt = (
        "Before translating, analyse these subtitle excerpts and produce a concise glossary.\n"
        "List: character names and relationships, recurring domain or technical terms, "
        "acronyms, tone/register (e.g. formal, casual, medical), and any terms that must stay consistent.\n"
        "One term or note per line. No commentary, no preamble, no headers.\n\n"
        "Subtitles:\n"
        f"{source_lines}"
    )
    try:
        return client.translate(prompt).strip()
    except Exception as exc:  # noqa: BLE001
        _log.warning("Glossary preflight failed, continuing without: %s", exc)
        return ""


def _append_glossary(context: TranslationContext, extracted: str) -> TranslationContext:
    existing = context.glossary.strip()
    extracted = extracted.strip()
    if not extracted:
        return context
    glossary = (
        f"User-provided glossary:\n{existing}\n\nAuto-extracted glossary:\n{extracted}" if existing else extracted
    )
    return TranslationContext(
        title=context.title,
        content_type=context.content_type,
        genre=context.genre,
        episode=context.episode,
        synopsis=context.synopsis,
        notes=context.notes,
        glossary=glossary,
    )


def translate_srt(
    input_file: str,
    output_file: str,
    target_lang: str = DEFAULT_TARGET_LANG,
    provider: str | None = None,
    model: str | None = None,
    context: TranslationContext | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    glossary_preflight: bool = True,
    quality_pass: bool = False,
) -> None:
    settings = get_settings()
    _provider = settings.provider_name(provider)
    _model = model or settings.translator_model
    ctx = TranslationContext.from_mapping(context)
    client = get_client(_provider, target_lang, _model, ctx)

    cues = [build_cue_info(cue) for cue in parse_srt(input_file)]
    groups = build_groups(cues)

    if glossary_preflight:
        _log.info("Running glossary preflight...")
        extracted = _extract_glossary(groups, client)
        if extracted:
            ctx = _append_glossary(ctx, extracted)
            client = get_client(_provider, target_lang, _model, ctx)

    translated_groups = translate_groups(groups, client, on_batch=on_progress)
    if quality_pass:
        _log.info("Running QA pass...")
        translated_groups = _qa_pass(groups, translated_groups, client)
        _validate_translations(groups, dict(enumerate(translated_groups)))
    translation_cache = {
        group.source_text: translated for group, translated in zip(groups, translated_groups) if group.source_text
    }

    def translate_fn(text: str) -> str:
        return _translate_one(text, client)

    output_lines: list[str] = []
    for group, translated in zip(groups, translated_groups):
        formatted_segments = format_group_output(group, translated, translate_fn, translation_cache)
        for cue_info, lines in zip(group.cues, formatted_segments):
            output_lines.append(str(cue_info.cue.index))
            output_lines.append(cue_info.cue.timestamp)
            output_lines.extend(lines)
            output_lines.append("")

    Path(output_file).write_text("\n".join(output_lines), encoding="utf-8")
