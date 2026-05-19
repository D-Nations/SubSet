from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from src.constants import PROVIDERS


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    translator_provider: str = "openai"
    translator_model: str | None = None

    openai_api_key: str = ""
    anthropic_api_key: str = ""
    google_api_key: str = ""
    groq_api_key: str = ""
    xai_api_key: str = ""

    openai_model: str | None = None
    anthropic_model: str | None = None
    gemini_model: str | None = None
    groq_model: str | None = None
    grok_model: str | None = None

    def provider_name(self, override: str | None = None) -> str:
        provider = override or self.translator_provider
        if provider not in PROVIDERS:
            raise ValueError(f"Unknown provider '{provider}'. Valid: {', '.join(PROVIDERS)}")
        return provider

    def api_key_for(self, provider: str) -> str:
        api_key_env = PROVIDERS[provider][0]
        return str(getattr(self, api_key_env.lower(), "") or "")

    def model_for(self, provider: str, override: str | None = None) -> str:
        _api_key_env, model_env, default_model = PROVIDERS[provider]
        return override or self.translator_model or getattr(self, model_env.lower()) or default_model


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    return AppSettings()
