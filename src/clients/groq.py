import os

from pydantic_ai import Agent

from src.clients._base import system_prompt

ENV_VAR = "GROQ_API_KEY"
DEFAULT_MODEL = "groq:llama-3.3-70b-versatile"


class GroqClient:
    def __init__(self, target_lang: str, model: str | None = None) -> None:
        if not os.getenv(ENV_VAR):
            raise ValueError(f"${ENV_VAR} not set")
        self._agent = Agent(model or DEFAULT_MODEL, output_type=str, system_prompt=system_prompt(target_lang))

    def translate(self, text: str) -> str:
        return self._agent.run_sync(text).output
