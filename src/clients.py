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
    def __init__(self, env_var: str, model: str, target_lang: str) -> None:
        if not os.getenv(env_var):
            raise ValueError(f"${env_var} not set")
        self._agent = Agent(model, output_type=str, system_prompt=system_prompt(target_lang))

    def translate(self, text: str) -> str:
        return self._agent.run_sync(text).output


PROVIDER_NAMES: list[str] = list(PROVIDERS)


def get_client(provider: str, target_lang: str, model: str | None = None) -> TranslationClient:
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider '{provider}'. Valid: {', '.join(PROVIDERS)}")
    api_key_env, model_env, default_model = PROVIDERS[provider]
    resolved_model = model or os.getenv(model_env) or default_model
    return LLMClient(api_key_env, resolved_model, target_lang)
