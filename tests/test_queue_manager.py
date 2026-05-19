from pathlib import Path

from src.constants import SOURCE_TYPE_SRT
from src.queue_manager import QueueEntry, QueueManager


def test_queue_manager_forwards_quality_pass_to_translate_srt(monkeypatch, tmp_path) -> None:
    calls = []
    input_file = tmp_path / "input.srt"
    output_file = tmp_path / "output.srt"
    input_file.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello.\n", encoding="utf-8")

    def fake_translate_srt(*args, **kwargs) -> None:
        calls.append((args, kwargs))
        Path(args[1]).write_text("translated", encoding="utf-8")

    monkeypatch.setattr("src.translation.translate_srt", fake_translate_srt)

    manager = QueueManager(tmp_path / "queue.json")
    manager.entries = [
        QueueEntry(
            input_file=str(input_file),
            output_file=str(output_file),
            target_lang="ja",
            source_type=SOURCE_TYPE_SRT,
            quality_pass=True,
        )
    ]

    manager.run()

    assert calls
    assert calls[0][1]["quality_pass"] is True
    assert manager.entries[0].status == "done"
