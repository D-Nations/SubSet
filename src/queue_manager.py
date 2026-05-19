import json
import logging
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from src.constants import (
    DEFAULT_OUTPUT_FORMAT,
    DEFAULT_QUEUE_FILE,
    DEFAULT_SOURCE_LANG,
    DEFAULT_TARGET_LANG,
    QUEUE_STATUS_DONE,
    QUEUE_STATUS_ERROR,
    QUEUE_STATUS_PENDING,
    QUEUE_STATUS_RUNNING,
    SOURCE_TYPE_SRT,
    SOURCE_TYPE_VIDEO,
    VIDEO_EXTENSIONS,
)
from src.models import TranslationContext

_log = logging.getLogger("subset")

_EPISODE_RE = re.compile(
    r"^(?P<title>.+?)"
    r"[.\s_-]+"
    r"(?:"
    r"[Ss](?P<s1>\d+)[Ee](?P<e1>\d+)"  # S01E02
    r"|(?P<s2>\d+)[xX](?P<e2>\d+)"  # 01x02
    r")",
    re.IGNORECASE,
)
_MOVIE_RE = re.compile(r"^(?P<title>.+?)[.\s_]+\((?P<year>\d{4})\)", re.IGNORECASE)


def _parse_media_filename(path: Path) -> TranslationContext:
    name = path.stem
    m = _EPISODE_RE.match(name)
    if m:
        title = re.sub(r"[._]", " ", m.group("title")).strip(" -")
        s = int(m.group("s1") or m.group("s2") or 0)
        e = int(m.group("e1") or m.group("e2") or 0)
        return TranslationContext(title=title, episode=f"S{s:02d}E{e:02d}")
    m = _MOVIE_RE.match(name)
    if m:
        title = re.sub(r"[._]", " ", m.group("title")).strip(" -")
        return TranslationContext(title=title, content_type="movie")
    return TranslationContext(title=re.sub(r"[._]", " ", name).strip(" -"))


@dataclass
class QueueEntry:
    input_file: str
    output_file: str
    target_lang: str
    source_lang: str = DEFAULT_SOURCE_LANG
    status: str = QUEUE_STATUS_PENDING
    error: str = ""
    source_type: str = SOURCE_TYPE_SRT
    subtitle_stream: int = 0  # stream index used when source_type == "video"
    output_format: str = DEFAULT_OUTPUT_FORMAT
    enabled: bool = True
    context: TranslationContext = field(default_factory=TranslationContext)
    quality_pass: bool = False

    @classmethod
    def from_dict(cls, item: dict) -> QueueEntry:
        data = item.copy()
        data["context"] = TranslationContext.from_mapping(data.get("context"))
        return cls(**data)


class QueueManager:
    def __init__(self, queue_file: Path = Path(DEFAULT_QUEUE_FILE)):
        self.queue_file = queue_file
        self.entries: list[QueueEntry] = []

    def add_directory(
        self,
        directory: str | Path,
        target_lang: str = DEFAULT_TARGET_LANG,
        source_lang: str = DEFAULT_SOURCE_LANG,
        recursive: bool = True,
        output_format: str = DEFAULT_OUTPUT_FORMAT,
        context: TranslationContext | None = None,
        quality_pass: bool = False,
    ) -> list[QueueEntry]:
        dir_path = Path(directory)
        glob = "**/*" if recursive else "*"
        existing = {e.input_file for e in self.entries}
        added: list[QueueEntry] = []

        for path in sorted(dir_path.glob(glob)):
            if not path.is_file():
                continue
            key = str(path)
            if key in existing:
                continue
            ext = path.suffix.lower()

            if ext in VIDEO_EXTENSIONS:
                output = path.with_name(f"{path.stem}.{target_lang}.{output_format}")
                entry = QueueEntry(
                    input_file=key,
                    output_file=str(output),
                    target_lang=target_lang,
                    source_lang=source_lang,
                    source_type=SOURCE_TYPE_VIDEO,
                    output_format=output_format,
                    context=context if context and not context.is_empty() else _parse_media_filename(path),
                    quality_pass=quality_pass,
                )
            else:
                continue

            self.entries.append(entry)
            added.append(entry)
            existing.add(key)

        return added

    def remove_by_index(self, index: int) -> None:
        if 0 <= index < len(self.entries):
            del self.entries[index]

    def pending(self) -> list[QueueEntry]:
        return [e for e in self.entries if e.status == QUEUE_STATUS_PENDING and e.enabled]

    def save(self) -> None:
        self.queue_file.write_text(
            json.dumps([asdict(e) for e in self.entries], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def load(self) -> None:
        if not self.queue_file.exists():
            return
        data = json.loads(self.queue_file.read_text(encoding="utf-8"))
        self.entries = [QueueEntry.from_dict(item) for item in data]

    def run(
        self,
        on_progress: Callable[[QueueEntry, int, int], None] | None = None,
        on_sub_progress: Callable[[QueueEntry, int, int, int, int], None] | None = None,
        remux: bool = False,
        keep_source: bool = False,
        quality_pass: bool = False,
    ) -> None:
        from src.extractor import extract_subtitles, remux_subtitles
        from src.translation import translate_srt

        pending = self.pending()
        total = len(pending)
        for i, entry in enumerate(pending):
            entry.status = QUEUE_STATUS_RUNNING
            if on_progress:
                on_progress(entry, i, total)
            _log.info("[%d/%d] Starting: %s", i + 1, total, entry.input_file)

            def make_sub_cb(e: QueueEntry, idx: int) -> Callable[[int, int], None]:
                def cb(done: int, total_batches: int) -> None:
                    if on_sub_progress:
                        on_sub_progress(e, idx, total, done, total_batches)

                return cb

            try:
                if entry.source_type == SOURCE_TYPE_VIDEO:
                    srt = extract_subtitles(entry.input_file, entry.subtitle_stream)
                    if srt is None:
                        raise RuntimeError("Subtitle extraction failed — no text subtitles found or ffmpeg error")
                    try:
                        translate_srt(
                            str(srt),
                            entry.output_file,
                            target_lang=entry.target_lang,
                            context=entry.context,
                            on_progress=make_sub_cb(entry, i),
                            quality_pass=entry.quality_pass or quality_pass,
                        )
                    finally:
                        if keep_source:
                            dest = srt.with_name(f"{srt.stem}.{entry.source_lang}.srt")
                            srt.replace(dest)
                        else:
                            srt.unlink(missing_ok=True)
                else:
                    translate_srt(
                        entry.input_file,
                        entry.output_file,
                        target_lang=entry.target_lang,
                        context=entry.context,
                        on_progress=make_sub_cb(entry, i),
                        quality_pass=entry.quality_pass or quality_pass,
                    )
                if remux and entry.source_type == SOURCE_TYPE_VIDEO:
                    import pycountry

                    lang = pycountry.languages.get(alpha_2=entry.target_lang)
                    iso3 = lang.alpha_3 if lang and hasattr(lang, "alpha_3") else entry.target_lang
                    remuxed = remux_subtitles(entry.input_file, entry.output_file, iso3)
                    _log.info("Remuxed: %s", remuxed)
                entry.status = QUEUE_STATUS_DONE
                entry.enabled = False
                _log.info("Done: %s", entry.output_file)
            except Exception as exc:  # noqa: BLE001
                entry.status = QUEUE_STATUS_ERROR
                entry.error = str(exc)
                _log.error("Failed: %s\n%s", entry.input_file, exc, exc_info=True)
                out = Path(entry.output_file)
                if out.exists():
                    out.unlink()
            if on_progress:
                on_progress(entry, i + 1, total)
