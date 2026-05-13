from typing import Protocol


def system_prompt(target_lang: str) -> str:
    return (
        f"You are a subtitle translator. Translate subtitles from English to {target_lang}. "
        "Return ONLY the translated text with no commentary. "
        "Preserve formatting, speaker dashes (-), and proper nouns."
    )


class TranslationClient(Protocol):
    def translate(self, text: str) -> str: ...
