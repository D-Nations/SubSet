from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_FIELDS = ("title", "content_type", "genre", "episode", "synopsis", "notes", "glossary")


@dataclass
class Cue:
    index: int
    timestamp: str
    lines: list[str]


@dataclass
class CueInfo:
    cue: Cue
    source_text: str
    plain_text: str
    style: str
    preserve_newlines: bool
    groupable: bool


@dataclass
class CueGroup:
    cues: list[CueInfo]
    style: str
    source_text: str
    weights: list[int]


@dataclass
class TranslationContext:
    title: str = ""
    content_type: str = ""
    genre: str = ""
    episode: str = ""
    synopsis: str = ""
    notes: str = ""
    glossary: str = ""

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | TranslationContext | None) -> TranslationContext:
        if isinstance(data, TranslationContext):
            return data
        if not data:
            return cls()

        values = {f: str(data.get(f, "") or "").strip() for f in _FIELDS}
        values["content_type"] = str(data.get("content_type", data.get("type", values["content_type"])) or "").strip()
        return cls(**values)

    @classmethod
    def from_file(cls, path: str | Path | None) -> TranslationContext:
        if not path:
            return cls()

        text = Path(path).read_text(encoding="utf-8-sig").strip()
        if not text:
            return cls()

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return cls(notes=text)

        if not isinstance(data, Mapping):
            raise TypeError("Context file must contain a JSON object or plain-text notes.")
        return cls.from_mapping(data)

    def merge(self, override: TranslationContext) -> TranslationContext:
        return TranslationContext(**{f: getattr(override, f) or getattr(self, f) for f in _FIELDS})

    def is_empty(self) -> bool:
        return not any(getattr(self, f).strip() for f in _FIELDS)

    def to_prompt(self) -> str:
        labels = {
            "title": "Title",
            "content_type": "Type",
            "genre": "Genre",
            "episode": "Episode",
            "synopsis": "Synopsis",
            "notes": "Notes",
            "glossary": "Glossary",
        }
        lines = [f"{labels[f]}: {getattr(self, f).strip()}" for f in _FIELDS if getattr(self, f).strip()]
        return "\n".join(lines)
