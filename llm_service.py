import math
import os
from collections.abc import Mapping, Sequence
from typing import Any

import ollama
from google import genai
from google.genai import types
from pydantic import TypeAdapter, ValidationError

__all__ = ["get_response", "LLMServiceError"]


DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen3:8b"
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_OLLAMA_TIMEOUT_SECONDS = 180.0


class LLMServiceError(Exception):
    """Base error for provider-independent LLM request and response failures."""


class _OllamaService:
    def __init__(self) -> None:
        self.base_url = os.getenv("OLLAMA_BASE_URL", DEFAULT_OLLAMA_BASE_URL).rstrip("/")
        self.model = os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)
        if not self.model:
            raise ValueError("OLLAMA_MODEL must not be empty")
        timeout_value = float(
            os.getenv("OLLAMA_TIMEOUT_SECONDS", str(DEFAULT_OLLAMA_TIMEOUT_SECONDS))
        )
        if not self.base_url:
            raise ValueError("OLLAMA_BASE_URL must not be empty")
        if not math.isfinite(timeout_value) or timeout_value <= 0:
            raise ValueError("OLLAMA_TIMEOUT_SECONDS must be a positive finite number")

        self.timeout = timeout_value

    async def chat(
        self,
        system_prompt: str,
        messages: Sequence[Mapping[str, str]],
        schema: dict[str, Any],
    ) -> str:
        """Send a schema-constrained request to the local Ollama service."""
        try:
            async with ollama.AsyncClient(
                host=self.base_url,
                timeout=self.timeout,
            ) as client:
                response = await client.chat(
                    model=self.model,
                    messages=[{"role": "system", "content": system_prompt}, *messages],
                    format=schema,
                    stream=False,
                )
        except Exception as error:
            raise LLMServiceError(f"Ollama SDK request failed: {error}") from error

        return response.message.content


class _GeminiService:
    def __init__(self) -> None:
        self.model = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        if not self.model:
            raise ValueError("GEMINI_MODEL must not be empty")

    async def chat(
        self,
        system_prompt: str,
        messages: Sequence[Mapping[str, str]],
        schema: dict[str, Any],
    ) -> Any:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise ValueError("GEMINI_API_KEY environment variable is not set")

        contents: list[types.ContentUnion] = [
            types.Content(
                role="model" if message["role"] == "assistant" else "user",
                parts=[types.Part.from_text(text=message["content"])],
            )
            for message in messages
        ]
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            response_mime_type="application/json",
            response_json_schema=schema,
        )

        client = None
        try:
            client = genai.Client(api_key=api_key)
            async with client.aio as async_client:
                response = await async_client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )
        except Exception as error:
            raise LLMServiceError(f"Gemini SDK request failed: {error}") from error
        finally:
            if client is not None:
                client.close()

        if response.parsed is None:
            raise LLMServiceError("Gemini did not return a parsed structured response")
        return response.parsed


async def get_response(
    system_prompt: str,
    messages: Sequence[Mapping[str, str]],
    *,
    response_schema: Any,
) -> Any:
    """Return the structured model response validated against the supplied type."""
    mode = os.getenv("USE_CLOUD_LLM")
    if mode is None:
        raise ValueError("USE_CLOUD_LLM must be set to true or false")
    mode = mode.strip().lower()
    if mode not in {"true", "false"}:
        raise ValueError("USE_CLOUD_LLM must be set to true or false")

    adapter = TypeAdapter(response_schema)
    schema = adapter.json_schema()
    try:
        if mode == "true":
            response = await _GeminiService().chat(system_prompt, messages, schema)
            return adapter.validate_python(response)
        response = await _OllamaService().chat(system_prompt, messages, schema)
        return adapter.validate_json(response)
    except ValidationError as error:
        raise LLMServiceError("LLM response does not match the requested schema") from error
