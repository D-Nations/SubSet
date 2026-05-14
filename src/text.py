import re

from src.constants import FULL_ITALIC_RE, TAG_RE


def strip_tags(text: str) -> str:
    return TAG_RE.sub("", text)


def normalize_spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def clean_translation(text: str) -> str:
    text = text.replace("\r", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\s+([、。！？…」』）])", r"\1", text)
    text = re.sub(r"([「『（])\s+", r"\1", text)
    text = re.sub(r"(?<=[぀-ヿ㐀-鿿]) (?=[぀-ヿ㐀-鿿])", "", text)
    return text.strip()


def is_full_italic(text: str) -> tuple[bool, str]:
    match = FULL_ITALIC_RE.match(text)
    if not match:
        return False, text

    inner = match.group(1).strip()
    if "<" in inner or ">" in inner:
        return False, text

    return True, inner


def join_source_lines(lines: list[str]) -> tuple[str, bool]:
    stripped = [line.strip() for line in lines if line.strip()]
    if not stripped:
        return "", False

    speaker_lines = all(line.startswith("-") for line in stripped)
    if speaker_lines:
        return "\n".join(stripped), True

    return normalize_spaces(" ".join(stripped)), False
