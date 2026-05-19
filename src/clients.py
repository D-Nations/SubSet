from typing import Protocol, TypeVar

from pydantic import BaseModel
from pydantic_ai import Agent

from src.models import TranslationContext
from src.settings import get_settings


def system_prompt(target_lang: str, context: TranslationContext | None = None) -> str:
    prompt = (
        f"You are a subtitle translator. Translate subtitles to {target_lang}. "
        "If a title or episode is provided and you recognise the content, draw on your knowledge of its characters, "
        "setting, and domain-specific vocabulary to produce accurate translations. "
        "Use any provided context to keep names, terminology, tone, and register consistent. "
        "Preserve speaker dashes (-), line breaks inside each item, and proper nouns "
        "unless the glossary or context says to localize them. "
        "Each item may be a subtitle fragment — use neighboring items and surrounding context to resolve "
        "pronouns, incomplete sentences, and ambiguous references. "
        "Produce natural target-language subtitles: concise, readable, and faithful to meaning over literal wording. "
        "Do not expand, explain, or add commentary. "
        "Pay special attention to negation, commands, warnings, permissions, and medical or technical instructions — "
        "preserve their polarity and force exactly. "
        "Return only the requested payload with no commentary."
    )
    if context and not context.is_empty():
        prompt += f"\n\nContext:\n{context.to_prompt()}"
    return prompt


T = TypeVar("T", bound=BaseModel)


class TranslationClient(Protocol):
    def translate(self, text: str) -> str: ...
    def translate_structured(self, text: str, output_type: type[T]) -> T: ...


class LLMClient:
    def __init__(
        self,
        api_key: str,
        api_key_env: str,
        model: str,
        target_lang: str,
        context: TranslationContext | None = None,
    ) -> None:
        if not api_key:
            raise ValueError(f"${api_key_env} not set")
        self._agent = Agent(model, output_type=str, system_prompt=system_prompt(target_lang, context))

    def translate(self, text: str) -> str:
        return self._agent.run_sync(text).output

    def translate_structured(self, text: str, output_type: type[T]) -> T:
        return self._agent.run_sync(text, output_type=output_type).output


def get_client(
    provider: str,
    target_lang: str,
    model: str | None = None,
    context: TranslationContext | None = None,
) -> TranslationClient:
    from src.constants import PROVIDERS

    settings = get_settings()
    provider = settings.provider_name(provider)
    api_key_env = PROVIDERS[provider][0]
    return LLMClient(
        settings.api_key_for(provider), api_key_env, settings.model_for(provider, model), target_lang, context
    )
