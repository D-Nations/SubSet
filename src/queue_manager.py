import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class QueueEntry:
    input_file: str
    output_file: str
    target_lang: str
    status: str = "pending"  # pending | running | done | error
    error: str = ""


class QueueManager:
    def __init__(self, queue_file: Path = Path("queue.json")):
        self.queue_file = queue_file
        self.entries: list[QueueEntry] = []

    def add_directory(self, directory: str | Path, target_lang: str = "ja", recursive: bool = True) -> list[QueueEntry]:
        dir_path = Path(directory)
        pattern = "**/*.srt" if recursive else "*.srt"
        existing = {e.input_file for e in self.entries}
        added: list[QueueEntry] = []

        for srt in sorted(dir_path.glob(pattern)):
            key = str(srt)
            if key in existing:
                continue
            output = srt.with_stem(srt.stem + f"_{target_lang}")
            entry = QueueEntry(input_file=key, output_file=str(output), target_lang=target_lang)
            self.entries.append(entry)
            added.append(entry)
            existing.add(key)

        return added

    def remove_by_index(self, index: int) -> None:
        if 0 <= index < len(self.entries):
            del self.entries[index]

    def pending(self) -> list[QueueEntry]:
        return [e for e in self.entries if e.status == "pending"]

    def save(self) -> None:
        self.queue_file.write_text(
            json.dumps([asdict(e) for e in self.entries], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def load(self) -> None:
        if not self.queue_file.exists():
            return
        data = json.loads(self.queue_file.read_text(encoding="utf-8"))
        self.entries = [QueueEntry(**item) for item in data]

    def run(self, on_progress: Callable[[QueueEntry, int, int], None] | None = None) -> None:
        from src.translation import translate_srt

        pending = self.pending()
        for i, entry in enumerate(pending):
            entry.status = "running"
            if on_progress:
                on_progress(entry, i, len(pending))
            try:
                translate_srt(entry.input_file, entry.output_file, target_lang=entry.target_lang)
                entry.status = "done"
            except Exception as exc:  # noqa: BLE001
                entry.status = "error"
                entry.error = str(exc)
            if on_progress:
                on_progress(entry, i + 1, len(pending))
