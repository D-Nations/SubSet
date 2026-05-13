from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_FIELDS = ("title", "content_type", "genre", "episode", "synopsis", "notes", "glossary")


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
    def from_mapping(cls, data: Mapping[str, Any] | TranslationContext | None) -> "TranslationContext":
        if isinstance(data, TranslationContext):
            return data
        if not data:
            return cls()

        values = {field: str(data.get(field, "") or "").strip() for field in _FIELDS}
        values["content_type"] = str(data.get("content_type", data.get("type", values["content_type"])) or "").strip()
        return cls(**values)

    @classmethod
    def from_file(cls, path: str | Path | None) -> "TranslationContext":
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
            raise ValueError("Context file must contain a JSON object or plain-text notes.")
        return cls.from_mapping(data)

    def merge(self, override: "TranslationContext") -> "TranslationContext":
        return TranslationContext(**{field: getattr(override, field) or getattr(self, field) for field in _FIELDS})

    def is_empty(self) -> bool:
        return not any(getattr(self, field).strip() for field in _FIELDS)

    def to_prompt(self) -> str:
        lines = []
        labels = {
            "title": "Title",
            "content_type": "Type",
            "genre": "Genre",
            "episode": "Episode",
            "synopsis": "Synopsis",
            "notes": "Notes",
            "glossary": "Glossary",
        }
        for field in _FIELDS:
            value = getattr(self, field).strip()
            if value:
                lines.append(f"{labels[field]}: {value}")
        return "\n".join(lines)
