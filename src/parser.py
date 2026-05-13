import re
from pathlib import Path

from src.models import Cue


def parse_srt(input_file: str) -> list[Cue]:
    text = Path(input_file).read_text(encoding="utf-8-sig")
    blocks = re.split(r"\n\s*\n", text.strip())
    cues: list[Cue] = []

    for block in blocks:
        lines = block.splitlines()
        if len(lines) < 3:
            continue
        cues.append(Cue(index=int(lines[0]), timestamp=lines[1], lines=lines[2:]))

    return cues
