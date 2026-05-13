from src.clients._base import TranslationClient
from src.clients.anthropic import AnthropicClient
from src.clients.gemini import GeminiClient
from src.clients.grok import GrokClient
from src.clients.groq import GroqClient
from src.clients.openai import OpenAIClient

_REGISTRY: dict[str, type] = {
    "openai": OpenAIClient,
    "anthropic": AnthropicClient,
    "gemini": GeminiClient,
    "groq": GroqClient,
    "grok": GrokClient,
}

PROVIDER_NAMES = list(_REGISTRY)


def get_client(provider: str, target_lang: str, model: str | None = None) -> TranslationClient:
    if provider not in _REGISTRY:
        raise ValueError(f"Unknown provider '{provider}'. Valid: {', '.join(_REGISTRY)}")
    return _REGISTRY[provider](target_lang, model)
