"""Live verification script for Triagen's configured OpenAI LLM and embedding models.

Usage (from repo root):
    uv run --project server python scripts/test_llm_models.py

Usage (from server/):
    uv run python ../scripts/test_llm_models.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

# Ensure `server/src` is importable regardless of current working directory.
REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_DIR = REPO_ROOT / "server"
SERVER_SRC = SERVER_DIR / "src"
if str(SERVER_SRC) not in sys.path:
    sys.path.insert(0, str(SERVER_SRC))

from server.config import Settings  # noqa: E402
from server.domains.agents.runner import generate_embeddings, run_openai_agent  # noqa: E402

SYSTEM_PROMPT = (
    "You are a diagnostic assistant. Respond ONLY with a valid JSON object "
    'matching: {"status": "ok", "model_ack": "<short greeting>", "issue_found": true}'
)

USER_PROMPT = (
    "Inspect this 2-line Python snippet and return the JSON diagnostic object:\n"
    "```python\n"
    "def get_user(db, user_id):\n"
    '    return db.execute(f"SELECT * FROM users WHERE id = {user_id}")\n'
    "```"
)


async def check_llm_model(label: str, model_name: str, settings: Settings) -> bool:
    """Invoke a configured chat model and print its JSON output and usage stats."""
    print(f"\n── Testing {label}: {model_name} ──")
    try:
        result = await run_openai_agent(
            model_name=model_name,
            system_instruction=SYSTEM_PROMPT,
            user_prompt=USER_PROMPT,
            temperature=0.1,
            max_output_tokens=200,
            settings=settings,
        )
        print("Status       : PASS")
        print(f"Latency      : {result.duration_ms} ms")
        print(f"Tokens       : input={result.input_tokens}, output={result.output_tokens}")
        print(f"JSON Output  : {json.dumps(result.parsed_json, indent=2)}")
        return True
    except Exception as exc:
        print("Status       : FAIL")
        print(f"Error        : {exc}")
        return False


async def check_embedding_model(settings: Settings) -> bool:
    """Invoke the configured embedding model and verify non-empty vector output."""
    print(f"\n── Testing Embedding Model: {settings.embedding_model} ──")
    try:
        vectors = await generate_embeddings(
            ["def hello_world(): return 'triagen'"],
            model_name=settings.embedding_model,
            settings=settings,
        )
        if not vectors or not vectors[0]:
            print("Status       : FAIL")
            print("Error        : Returned empty embedding vector.")
            return False

        print("Status       : PASS")
        print(f"Dimensions   : {len(vectors[0])}")
        print(f"Sample[:5]   : {vectors[0][:5]}")
        return True
    except Exception as exc:
        print("Status       : FAIL")
        print(f"Error        : {exc}")
        return False


async def main() -> int:
    env_file = SERVER_DIR / ".env"
    settings = Settings(_env_file=env_file if env_file.exists() else None)

    if not settings.openai_api_key or settings.openai_api_key == "REPLACE_ME":
        print("ERROR: OPENAI_API_KEY is not set in server/.env or environment.")
        return 1

    print("Running OpenAI model health check...")
    results = [
        await check_llm_model(
            "Fast Model (Triage/Security/Style/Test/Context)", settings.openai_fast_model, settings
        ),
        await check_llm_model("Pro Model (Aggregator)", settings.openai_pro_model, settings),
        await check_embedding_model(settings),
    ]

    passed = sum(1 for ok in results if ok)
    total = len(results)
    print(f"\nSummary: {passed}/{total} checks passed.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
