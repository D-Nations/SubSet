import re

_SENTENCE_END_RE = re.compile(r'(?:[.!?…]["\')\]]*\s*|[-–—]\s*)$')

# Title-case words that are NOT proper nouns
_COMMON_TITLE_CASE = frozenset(
    {
        "A",
        "An",
        "The",
        "And",
        "But",
        "Or",
        "So",
        "Yet",
        "Nor",
        "For",
        "At",
        "By",
        "From",
        "In",
        "Into",
        "Of",
        "On",
        "To",
        "Up",
        "With",
        "About",
        "After",
        "Against",
        "Before",
        "Behind",
        "Below",
        "Between",
        "During",
        "Inside",
        "Near",
        "Off",
        "Outside",
        "Over",
        "Since",
        "Through",
        "Under",
        "Until",
        "Upon",
        "Within",
        "Without",
        "He",
        "She",
        "It",
        "We",
        "You",
        "They",
        "Me",
        "Him",
        "Her",
        "Us",
        "Them",
        "I",
        "My",
        "Your",
        "His",
        "Its",
        "Our",
        "Their",
        "This",
        "That",
        "These",
        "Those",
        "Who",
        "What",
        "Which",
        "Is",
        "Are",
        "Was",
        "Were",
        "Be",
        "Been",
        "Being",
        "Do",
        "Does",
        "Did",
        "Has",
        "Have",
        "Had",
        "Will",
        "Would",
        "Could",
        "Should",
        "May",
        "Might",
        "Can",
        "Must",
        "Not",
        "No",
        "Yes",
        "Oh",
        "Ah",
        "Hey",
        "Ok",
        "Okay",
        "Come",
        "Get",
        "Go",
        "Look",
        "See",
        "Tell",
        "Know",
        "Think",
        "Want",
        "Need",
        "Like",
        "Make",
        "Take",
        "Give",
        "Let",
        "Put",
        "Just",
        "Still",
        "Even",
        "Also",
        "Too",
        "Very",
        "More",
        "Most",
        "Mr",
        "Mrs",
        "Ms",
        "Dr",
        "Sir",
        "Well",
        "Now",
        "Then",
        "Here",
        "There",
        "Where",
        "When",
        "Why",
        "How",
    }
)


def _at_sentence_start(text: str, pos: int) -> bool:
    prefix = text[:pos].rstrip()
    if not prefix:
        return True
    return bool(_SENTENCE_END_RE.search(prefix))


def _find_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for m in re.finditer(r"\b[A-Z][a-z']+\b", text):
        word = m.group()
        if word in _COMMON_TITLE_CASE:
            continue
        if _at_sentence_start(text, m.start()):
            continue
        spans.append((m.start(), m.end()))
    return spans


def protect(text: str) -> tuple[str, list[str]]:
    """Replace proper noun candidates with 【N】 tokens. Returns (protected_text, originals)."""
    spans = _find_spans(text)
    if not spans:
        return text, []

    words: list[str] = []
    parts: list[str] = []
    prev = 0
    for i, (start, end) in enumerate(spans):
        parts.append(text[prev:start])
        parts.append(f"【{i}】")
        words.append(text[start:end])
        prev = end
    parts.append(text[prev:])
    return "".join(parts), words


def restore(text: str, words: list[str]) -> str:
    """Replace 【N】 tokens back with original words."""
    for i, word in enumerate(words):
        text = text.replace(f"【{i}】", word)
    return text
