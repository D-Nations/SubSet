import os
from typing import Protocol

from pydantic_ai import Agent

from src.constants import PROVIDERS


def system_prompt(target_lang: str) -> str:
    return (
        f"You are a subtitle translator. Translate subtitles from English to {target_lang}. "
        "Return ONLY the translated text with no commentary. "
        "Preserve formatting, speaker dashes (-), and proper nouns."
    )


class TranslationClient(Protocol):
    def translate(self, text: str) -> str: ...


class LLMClient:
    def __init__(self, env_var: str, default_model: str, target_lang: str, model: str | None = None) -> None:
        if not os.getenv(env_var):
            raise ValueError(f"${env_var} not set")
        self._agent = Agent(model or default_model, output_type=str, system_prompt=system_prompt(target_lang))

    def translate(self, text: str) -> str:
        return self._agent.run_sync(text).output


PROVIDER_NAMES: list[str] = list(PROVIDERS)


def get_client(provider: str, target_lang: str, model: str | None = None) -> TranslationClient:
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider '{provider}'. Valid: {', '.join(PROVIDERS)}")
    env_var, default_model = PROVIDERS[provider]
    return LLMClient(env_var, default_model, target_lang, model)
