import os

from pydantic_ai import Agent

from src.clients._base import system_prompt

ENV_VAR = "ANTHROPIC_API_KEY"
DEFAULT_MODEL = "anthropic:claude-haiku-4-5-20251001"


class AnthropicClient:
    def __init__(self, target_lang: str, model: str | None = None) -> None:
        if not os.getenv(ENV_VAR):
            raise ValueError(f"${ENV_VAR} not set")
        self._agent = Agent(model or DEFAULT_MODEL, output_type=str, system_prompt=system_prompt(target_lang))

    def translate(self, text: str) -> str:
        return self._agent.run_sync(text).output
