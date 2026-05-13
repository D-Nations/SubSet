import re
from dataclasses import dataclass

TAG_RE = re.compile(r"<[^>]+>")
FULL_ITALIC_RE = re.compile(r"^\s*<i>(.*)</i>\s*$", re.DOTALL)
PACK_SEPARATOR = "@@ZXSEP@@"
END_PUNCTUATION = {".", "!", "?", '"', "”"}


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
