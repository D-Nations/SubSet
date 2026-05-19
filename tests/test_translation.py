import json

import pytest

from src.models import TranslationContext
from src.translation import _parse_group_translations, translate_srt


def test_parse_group_translations_from_fenced_json() -> None:
    response = """```json
{"translations":[{"id":0,"translation":"一つ"},{"id":1,"translation":"二つ"}]}
```"""

    assert _parse_group_translations(response, [0, 1]) == {0: "一つ", 1: "二つ"}


def test_translate_srt_runs_glossary_preflight_then_group_request(monkeypatch, tmp_path) -> None:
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
            if "Input JSON:\n" not in text:
                return "Name = 名前"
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

    assert len(calls) == 2
    assert contexts[0].title == "Example Show"
    assert contexts[1].glossary == "Name = 名前"
    assert '"id": 0' in calls[1]
    assert '"id": 1' in calls[1]
    assert "translated-0" in output_file.read_text(encoding="utf-8")
    assert "translated-1" in output_file.read_text(encoding="utf-8")


def test_translate_srt_appends_extracted_glossary_to_user_glossary(monkeypatch, tmp_path) -> None:
    input_file = tmp_path / "input.srt"
    output_file = tmp_path / "output.srt"
    input_file.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello there.\n", encoding="utf-8")

    contexts = []

    class FakeClient:
        def translate(self, text: str) -> str:
            if "Input JSON:\n" not in text:
                return "Auto Term = 自動用語"
            payload = json.loads(text.split("Input JSON:\n", 1)[1])
            return json.dumps(
                {"translations": [{"id": group["id"], "translation": "translated"} for group in payload["groups"]]}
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
        context=TranslationContext(glossary="User Term = ユーザー用語"),
    )

    assert contexts[1].glossary
    assert "User Term = ユーザー用語" in contexts[1].glossary
    assert "Auto Term = 自動用語" in contexts[1].glossary


def test_translate_srt_raises_when_response_omits_translation_id(monkeypatch, tmp_path) -> None:
    input_file = tmp_path / "input.srt"
    output_file = tmp_path / "output.srt"
    input_file.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nHello there.\n\n2\n00:00:03,000 --> 00:00:04,000\nGoodbye now.\n",
        encoding="utf-8",
    )

    class FakeClient:
        def translate(self, text: str) -> str:
            payload = json.loads(text.split("Input JSON:\n", 1)[1])
            return json.dumps({"translations": [{"id": payload["groups"][0]["id"], "translation": "translated"}]})

    monkeypatch.setattr("src.translation.get_client", lambda *args, **kwargs: FakeClient())

    with pytest.raises(ValueError, match="missing translation ids|Translation missing"):
        translate_srt(str(input_file), str(output_file), glossary_preflight=False)


def test_translate_srt_structured_fallback_succeeds_after_split(monkeypatch, tmp_path) -> None:
    input_file = tmp_path / "input.srt"
    output_file = tmp_path / "output.srt"
    input_file.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nHello there.\n\n2\n00:00:03,000 --> 00:00:04,000\nGoodbye now.\n",
        encoding="utf-8",
    )

    class FakeClient:
        def translate(self, text: str) -> str:
            payload = json.loads(text.split("Input JSON:\n", 1)[1])
            groups = payload["groups"]
            if len(groups) > 1:
                raise RuntimeError("batch too large")
            return json.dumps(
                {"translations": [{"id": groups[0]["id"], "translation": f"translated-{groups[0]['id']}"}]}
            )

    monkeypatch.setattr("src.translation.get_client", lambda *args, **kwargs: FakeClient())

    translate_srt(str(input_file), str(output_file), glossary_preflight=False)

    output = output_file.read_text(encoding="utf-8")
    assert "translated-0" in output
    assert "translated-1" in output


def test_translate_srt_uses_structured_client_output_when_available(monkeypatch, tmp_path) -> None:
    input_file = tmp_path / "input.srt"
    output_file = tmp_path / "output.srt"
    input_file.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello there.\n", encoding="utf-8")

    class FakeClient:
        def translate(self, text: str) -> str:
            raise AssertionError(f"unexpected string translation call: {text}")

        def translate_structured(self, text: str, output_type):
            payload = json.loads(text.split("Input JSON:\n", 1)[1])
            return output_type.model_validate(
                {
                    "translations": [
                        {"id": group["id"], "translation": f"structured-{group['id']}"} for group in payload["groups"]
                    ]
                }
            )

    monkeypatch.setattr("src.translation.get_client", lambda *args, **kwargs: FakeClient())

    translate_srt(str(input_file), str(output_file), glossary_preflight=False)

    assert "structured-0" in output_file.read_text(encoding="utf-8")


def test_translate_srt_quality_pass_applies_returned_correction(monkeypatch, tmp_path) -> None:
    input_file = tmp_path / "input.srt"
    output_file = tmp_path / "output.srt"
    input_file.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nHello there.\n\n2\n00:00:03,000 --> 00:00:04,000\nGoodbye now.\n",
        encoding="utf-8",
    )

    class FakeClient:
        def translate(self, text: str) -> str:
            payload = json.loads(text.split("Input JSON:\n", 1)[1])
            if "pairs" in payload:
                return json.dumps({"corrections": [{"id": 1, "translation": "corrected-1"}]})
            return json.dumps(
                {
                    "translations": [
                        {"id": group["id"], "translation": f"translated-{group['id']}"} for group in payload["groups"]
                    ]
                }
            )

    monkeypatch.setattr("src.translation.get_client", lambda *args, **kwargs: FakeClient())

    translate_srt(str(input_file), str(output_file), glossary_preflight=False, quality_pass=True)

    output = output_file.read_text(encoding="utf-8")
    assert "translated-0" in output
    assert "corrected-1" in output
    assert "translated-1" not in output
