"""PullSense Server — Agents: OpenAI LLM & Embedding Runner."""

from __future__ import annotations

import json
import time
from typing import Any

from openai import AsyncOpenAI

from server.config import Settings, get_settings
from server.infrastructure import get_logger

logger = get_logger(__name__)


def get_openai_client(settings: Settings | None = None) -> AsyncOpenAI:
    """Initialize an AsyncOpenAI client bound to the active event loop."""
    settings = settings or get_settings()
    if not settings.openai_api_key:
        raise ValueError("OPENAI_API_KEY must be configured to run OpenAI agents.")

    client_kwargs: dict[str, Any] = {"api_key": settings.openai_api_key}
    if settings.openai_base_url:
        client_kwargs["base_url"] = settings.openai_base_url

    return AsyncOpenAI(**client_kwargs)


class AgentExecutionResult:
    """Structured result returned by an agent invocation."""

    def __init__(
        self,
        raw_text: str,
        parsed_json: dict[str, Any],
        input_tokens: int = 0,
        output_tokens: int = 0,
        duration_ms: int = 0,
    ) -> None:
        self.raw_text = raw_text
        self.parsed_json = parsed_json
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.duration_ms = duration_ms


async def run_openai_agent(
    model_name: str,
    system_instruction: str,
    user_prompt: str,
    temperature: float = 0.2,
    max_output_tokens: int = 4096,
    settings: Settings | None = None,
) -> AgentExecutionResult:
    """Execute a prompt against OpenAI Chat Completions with JSON response formatting."""
    client = get_openai_client(settings)
    start_time = time.perf_counter()

    response = await client.chat.completions.create(
        model=model_name,
        messages=[
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt},
        ],
        temperature=temperature,
        max_tokens=max_output_tokens,
        response_format={"type": "json_object"},
    )

    elapsed_ms = int((time.perf_counter() - start_time) * 1000)

    raw_text = "{}"
    if response.choices and response.choices[0].message.content:
        raw_text = response.choices[0].message.content

    try:
        parsed_json = json.loads(raw_text)
    except json.JSONDecodeError:
        clean_text = raw_text.strip()
        if clean_text.startswith("```"):
            clean_text = clean_text.split("\n", 1)[-1].rsplit("\n", 1)[0].strip()
        parsed_json = json.loads(clean_text)

    input_tokens = 0
    output_tokens = 0
    if response.usage:
        input_tokens = response.usage.prompt_tokens or 0
        output_tokens = response.usage.completion_tokens or 0

    logger.info(
        "agent_run_completed",
        model=model_name,
        duration_ms=elapsed_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )

    return AgentExecutionResult(
        raw_text=raw_text,
        parsed_json=parsed_json,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_ms=elapsed_ms,
    )


async def generate_embeddings(
    texts: list[str] | str,
    model_name: str | None = None,
    settings: Settings | None = None,
) -> list[list[float]]:
    """Generate vector embeddings for input text(s) using OpenAI Embeddings."""
    settings = settings or get_settings()
    model = model_name or settings.embedding_model

    input_list = [texts] if isinstance(texts, str) else texts
    if not input_list:
        return []

    try:
        client = get_openai_client(settings)
        response = await client.embeddings.create(
            model=model,
            input=input_list,
        )
        sorted_items = sorted(response.data, key=lambda item: item.index)
        return [list(item.embedding) for item in sorted_items]
    except Exception as e:
        logger.warning("generate_embeddings_failed", model=model, error=str(e))
        return [[] for _ in input_list]
