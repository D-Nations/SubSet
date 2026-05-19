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
        _log.debug("Direct JSON parse failed, attempting bracket extraction: %s", exc)
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and start < end:
            return json.loads(text[start : end + 1])
        start = text.find("[")
        end = text.rfind("]")
        if start != -1 and end != -1 and start < end:
            return json.loads(text[start : end + 1])
        _log.error("LLM response could not be parsed as JSON. Response (first 200 chars): %r", text[:200])
        raise ValueError("LLM response was not valid JSON.") from exc


def _parse_group_translations(response: str, expected_ids: Sequence[int]) -> dict[int, str]:
    return TranslationBatch.model_validate(_parse_json_response(response)).as_dict(expected_ids)


def _validate_translations(groups: list[CueGroup], translations: dict[int, str]) -> None:
    missing = set(range(len(groups))) - set(translations.keys())
    if missing:
        _log.error("Translation missing for %d group ID(s): %s", len(missing), sorted(missing))
        raise ValueError(f"Translation missing for group IDs: {sorted(missing)}")

    issues = 0
    for group_id, text in translations.items():
        if not text.strip():
            _log.warning("Group %d: empty translation (source: %r)", group_id, groups[group_id].source_text[:60])
            issues += 1
            continue
        if _MARKDOWN_FENCE_RE.search(text):
            _log.warning("Group %d: Markdown fence artifact leaked into translation", group_id)
            issues += 1
        if _JSON_ARTIFACT_RE.match(text):
            _log.warning("Group %d: JSON artifact leaked into translation (starts with: %r)", group_id, text[:40])
            issues += 1
        counts: dict[str, int] = {}
        for m in _SRT_TAG_RE.finditer(text):
            tag = m.group(2).lower()
            counts[tag] = counts.get(tag, 0) + (-1 if m.group(1) == "/" else 1)
        for tag, count in counts.items():
            if count != 0:
                _log.warning("Group %d: unbalanced <%s> tag (net %+d)", group_id, tag, count)
                issues += 1

    if issues:
        _log.warning("Validation found %d issue(s) across %d translation(s)", issues, len(translations))
    else:
        _log.debug("Validation passed: %d translation(s), no issues", len(translations))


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
    _log.debug(
        "Sending batch: %d group(s), IDs %d–%d, context_before=%d, context_after=%d",
        len(batch),
        expected_ids[0],
        expected_ids[-1],
        len(context_before) if context_before else 0,
        len(context_after) if context_after else 0,
    )
    output = _structured_output(client, _build_group_request(batch, context_before, context_after), TranslationBatch)
    if not isinstance(output, TranslationBatch):
        raise TypeError("Structured translation output was not a TranslationBatch.")
    result = output.as_dict(expected_ids)
    _log.debug("Batch received: %d translation(s), IDs %d–%d", len(result), expected_ids[0], expected_ids[-1])
    return result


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
            _log.error(
                "Batch IDs %d–%d: model returned wrong/missing IDs — not bisecting: %s",
                chunk[0][0],
                chunk[-1][0],
                exc,
            )
            raise
        if len(chunk) == 1:
            group_id, group = chunk[0]
            _log.warning(
                "Group %d: structured batch failed (%s: %s), falling back to plain translation. Source: %r",
                group_id,
                type(exc).__name__,
                exc,
                group.source_text[:60],
            )
            translations[group_id] = _translate_one(group.source_text, client)
            return
        mid = len(chunk) // 2
        _log.warning(
            "Batch of %d (IDs %d–%d) failed (%s: %s), bisecting into [%d–%d] and [%d–%d]",
            len(chunk),
            chunk[0][0],
            chunk[-1][0],
            type(exc).__name__,
            exc,
            chunk[0][0],
            chunk[mid - 1][0],
            chunk[mid][0],
            chunk[-1][0],
        )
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
    _log.info("Starting translation: %d group(s) in %d chunk(s) of up to %d", len(groups), len(chunks), batch_size)
    translations: dict[int, str] = {}

    for i, chunk in enumerate(chunks):
        _log.debug("Chunk %d/%d: %d group(s), IDs %d–%d", i + 1, len(chunks), len(chunk), chunk[0][0], chunk[-1][0])
        prev_groups = [g for _, g in chunks[i - 1][-_NEIGHBOR_CONTEXT:]] if i > 0 else None
        next_groups = [g for _, g in chunks[i + 1][:_NEIGHBOR_CONTEXT]] if i < len(chunks) - 1 else None
        _translate_chunk_bisect(chunk, client, translations, prev_groups, next_groups)
        if on_batch:
            on_batch(i + 1, len(chunks))

    _log.info("All %d chunk(s) translated (%d group(s) total)", len(chunks), len(translations))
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
        result = QACorrectionBatch.model_validate(_parse_json_response(response)).as_dict()
        _log.debug("QA correction batch parsed: %d correction(s)", len(result))
        return result
    except (ValueError, TypeError) as exc:
        _log.warning(
            "Failed to parse QA corrections (%s: %s). Response (first 200 chars): %r",
            type(exc).__name__,
            exc,
            response[:200],
        )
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
    _log.info("QA pass: %d pair(s) in %d batch(es)", len(pairs), len(chunks))
    corrections_total = 0
    for i, chunk in enumerate(chunks):
        _log.debug("QA batch %d/%d: %d pair(s), IDs %d–%d", i + 1, len(chunks), len(chunk), chunk[0][0], chunk[-1][0])
        try:
            output = _structured_output(client, _build_qa_request(chunk), QACorrectionBatch)
            if not isinstance(output, QACorrectionBatch):
                raise TypeError("Structured QA output was not a QACorrectionBatch.")
            corrections = output.as_dict()
            for group_id, corrected in corrections.items():
                if 0 <= group_id < len(result):
                    result[group_id] = corrected
                    corrections_total += 1
                else:
                    _log.warning(
                        "QA batch %d/%d: correction for out-of-range ID %d (total groups: %d)",
                        i + 1,
                        len(chunks),
                        group_id,
                        len(result),
                    )
        except Exception as exc:  # noqa: BLE001
            _log.warning("QA batch %d/%d failed, skipping (%s: %s)", i + 1, len(chunks), type(exc).__name__, exc)
    _log.info("QA pass complete: %d correction(s) applied across %d group(s)", corrections_total, len(groups))
    return result


def _extract_glossary(groups: list[CueGroup], client: TranslationClient) -> str:
    if not groups:
        return ""
    step = max(1, len(groups) // _GLOSSARY_SAMPLE_MAX)
    sampled = [groups[i] for i in range(0, len(groups), step)][:_GLOSSARY_SAMPLE_MAX]
    _log.debug("Glossary preflight: sampling %d/%d group(s) (step=%d)", len(sampled), len(groups), step)
    source_lines = "\n".join(strip_tags(g.source_text) for g in sampled if g.source_text.strip())
    prompt = (
        "Before translating, analyze these subtitle excerpts and produce a concise glossary.\n"
        "List: character names and relationships, recurring domain or technical terms, "
        "acronyms, tone/register (e.g. formal, casual, medical), and any terms that must stay consistent.\n"
        "One term or note per line. No commentary, no preamble, no headers.\n\n"
        "Subtitles:\n"
        f"{source_lines}"
    )
    try:
        result = client.translate(prompt).strip()
        _log.info(
            "Glossary preflight: extracted %d char(s) across %d line(s)",
            len(result),
            result.count("\n") + 1 if result else 0,
        )
        return result
    except Exception as exc:  # noqa: BLE001
        _log.warning("Glossary preflight failed (%s: %s), continuing without glossary", type(exc).__name__, exc)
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
    _model = settings.model_for(_provider, model)
    _log.info(
        "translate_srt: %s → %s | provider=%s model=%s lang=%s glossary_preflight=%s quality_pass=%s",
        input_file,
        output_file,
        _provider,
        _model,
        target_lang,
        glossary_preflight,
        quality_pass,
    )
    ctx = TranslationContext.from_mapping(context)
    client = get_client(_provider, target_lang, _model, ctx)

    cues = [build_cue_info(cue) for cue in parse_srt(input_file)]
    groups = build_groups(cues)
    _log.info("Parsed %d cue(s) into %d group(s)", len(cues), len(groups))

    if glossary_preflight:
        _log.info("Running glossary preflight...")
        extracted = _extract_glossary(groups, client)
        if extracted:
            ctx = _append_glossary(ctx, extracted)
            client = get_client(_provider, target_lang, _model, ctx)
            _log.info("Client rebuilt with merged glossary (%d char(s))", len(ctx.glossary))
        else:
            _log.info("Glossary preflight produced no terms; proceeding without")

    translated_groups = translate_groups(groups, client, on_batch=on_progress)
    _log.info("Main translation complete: %d group(s)", len(translated_groups))

    if quality_pass:
        _log.info("Running QA pass...")
        translated_groups = _qa_pass(groups, translated_groups, client)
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
    _log.info("Output written: %s (%d line(s))", output_file, len(output_lines))
