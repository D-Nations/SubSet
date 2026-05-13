import json

from src.context import TranslationContext
from src.translation import _parse_group_translations, translate_srt


def test_parse_group_translations_from_fenced_json() -> None:
    response = """```json
{"translations":[{"id":0,"translation":"一つ"},{"id":1,"translation":"二つ"}]}
```"""

    assert _parse_group_translations(response, [0, 1]) == {0: "一つ", 1: "二つ"}


def test_translate_srt_sends_one_group_request(monkeypatch, tmp_path) -> None:
    input_file = tmp_path / "input.srt"
    output_file = tmp_path / "output.srt"
    input_file.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nHello there.\n\n2\n00:00:03,000 --> 00:00:04,000\nGoodbye now.\n",
        encoding="utf-8",
    )

    calls = []
    contexts = []

    class FakeClient:
        def translate(self, text: str) -> str:
            calls.append(text)
            payload = json.loads(text.split("Input JSON:\n", 1)[1])
            return json.dumps(
                {
                    "translations": [
                        {"id": group["id"], "translation": f"translated-{group['id']}"} for group in payload["groups"]
                    ]
                }
            )

    def fake_get_client(
        provider: str,
        target_lang: str,
        model: str | None = None,
        context: TranslationContext | None = None,
    ) -> FakeClient:
        contexts.append(context)
        return FakeClient()

    monkeypatch.setattr("src.translation.get_client", fake_get_client)

    translate_srt(
        str(input_file),
        str(output_file),
        context=TranslationContext(title="Example Show", episode="S01E01"),
    )

    assert len(calls) == 1
    assert contexts[0].title == "Example Show"
    assert '"id": 0' in calls[0]
    assert '"id": 1' in calls[0]
    assert "translated-0" in output_file.read_text(encoding="utf-8")
    assert "translated-1" in output_file.read_text(encoding="utf-8")
