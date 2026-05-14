from src.constants import END_PUNCTUATION, TAG_RE
from src.models import Cue, CueGroup, CueInfo
from src.text import is_full_italic, join_source_lines, normalize_spaces, strip_tags


def build_cue_info(cue: Cue) -> CueInfo:
    source_text, preserve_newlines = join_source_lines(cue.lines)
    full_italic, inner_text = is_full_italic(source_text)

    if full_italic:
        plain_text = inner_text
        style = "full_italic"
    else:
        plain_text = strip_tags(source_text)
        style = "formatted" if TAG_RE.search(source_text) else "plain"

    plain_text = normalize_spaces(plain_text)
    groupable = not preserve_newlines and style in {"plain", "full_italic"}

    return CueInfo(
        cue=cue,
        source_text=inner_text if full_italic else source_text,
        plain_text=plain_text,
        style=style,
        preserve_newlines=preserve_newlines,
        groupable=groupable,
    )


def looks_incomplete(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False

    if stripped.endswith(("...", "…", ",", ";", ":")):
        return True

    return stripped[-1] not in END_PUNCTUATION


def should_merge(prev: CueInfo, nxt: CueInfo) -> bool:
    if not prev.groupable or not nxt.groupable:
        return False
    if prev.style != nxt.style:
        return False
    if not prev.plain_text or not nxt.plain_text:
        return False

    return bool(looks_incomplete(prev.plain_text) and nxt.plain_text[:1].islower())


def build_groups(cues: list[CueInfo], max_group_size: int = 4) -> list[CueGroup]:
    groups: list[CueGroup] = []
    i = 0

    while i < len(cues):
        group = [cues[i]]

        while (
            i + len(group) < len(cues) and len(group) < max_group_size and should_merge(group[-1], cues[i + len(group)])
        ):
            group.append(cues[i + len(group)])

        groups.append(
            CueGroup(
                cues=group,
                style=group[0].style,
                source_text=" ".join(c.source_text for c in group),
                weights=[max(1, len(c.plain_text)) for c in group],
            )
        )
        i += len(group)

    return groups
