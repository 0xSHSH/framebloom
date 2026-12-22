"""
Framebloom — LLM client service (NVIDIA NIM / Groq fallback).

Wraps an OpenAI-compatible client with:
  - call_llm()      → dict   (JSON mode, for planning)
  - call_llm_text() → str    (streaming, for code generation)
  - Exponential-backoff retries via tenacity
  - Deterministic stub fallback when no API key is set
"""
from __future__ import annotations

import json
import os
import re

from dotenv import load_dotenv
load_dotenv()
from typing import Any, Dict, Optional

import structlog
from pydantic import BaseModel, ValidationError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

log: structlog.BoundLogger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# LLM client — NVIDIA NIM (default) → Groq (fallback) → stubs
# ---------------------------------------------------------------------------

_NVIDIA_API_KEY: str | None = os.getenv("NVIDIA_API_KEY")
_NVIDIA_MODEL: str = os.getenv("NVIDIA_MODEL", "qwen/qwen3.5-397b-a17b")
_NVIDIA_BASE_URL: str = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")

_OPENROUTER_API_KEY: str | None = os.getenv("OPENROUTER_API_KEY")
_OPENROUTER_MODEL: str = os.getenv("OPENROUTER_MODEL", "anthropic/claude-3.5-sonnet")
_OPENROUTER_BASE_URL: str = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")

_GROQ_API_KEY: str | None = os.getenv("GROQ_API_KEY")
_GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")

_TARGET_PROVIDER: str = os.getenv("LLM_PROVIDER", "nvidia").lower()

_llm_client = None
_llm_model: str = ""
_llm_provider: str = ""

# Try Target Provider first, then fallback
if _TARGET_PROVIDER == "openrouter" and _OPENROUTER_API_KEY:
    try:
        from openai import OpenAI  # type: ignore[import-not-found]
        _llm_client = OpenAI(api_key=_OPENROUTER_API_KEY, base_url=_OPENROUTER_BASE_URL)
        _llm_model = _OPENROUTER_MODEL
        _llm_provider = "openrouter"
        log.info("OpenRouter client initialised", model=_llm_model)
    except ImportError:
        log.warning("openai package not installed — run: pip install openai")

if _llm_client is None and _NVIDIA_API_KEY:
    try:
        from openai import OpenAI  # type: ignore[import-not-found]

        _llm_client = OpenAI(api_key=_NVIDIA_API_KEY, base_url=_NVIDIA_BASE_URL)
        _llm_model = _NVIDIA_MODEL
        _llm_provider = "nvidia"
        log.info("NVIDIA client initialised", model=_llm_model, base_url=_NVIDIA_BASE_URL)
    except ImportError:
        log.warning("openai package not installed — run: pip install openai")

if _llm_client is None and _GROQ_API_KEY:
    try:
        from groq import Groq  # type: ignore[import-not-found]

        _llm_client = Groq(api_key=_GROQ_API_KEY)
        _llm_model = _GROQ_MODEL
        _llm_provider = "groq"
        log.info("Groq client initialised", model=_llm_model)
    except ImportError:
        log.warning("groq package not installed — run: pip install groq")

if _llm_client is None:
    log.warning("No LLM API key set — LLM calls will return stub responses")

# Keep _genai_text_client alias so base.py can detect stub mode without changing
# its import (it checks `if _genai_text_client is None`).
_genai_text_client = _llm_client


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _extract_json(text: str) -> Dict[str, Any]:
    """Strip markdown fences and parse first JSON object in the response."""
    cleaned = re.sub(r"^```(?:json)?\s*\n?", "", text.strip(), flags=re.MULTILINE)
    cleaned = re.sub(r"\n?```\s*$", "", cleaned, flags=re.MULTILINE)
    # Handle <think>...</think> blocks from reasoning models
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL).strip()
    return json.loads(cleaned.strip())


def _strip_code_fences(text: str) -> str:
    """Remove markdown code fences or extract from JSON wrapper."""
    # Remove reasoning block if present
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()

    # Check if it's a JSON wrapper {"code": "..."}
    try:
        data = json.loads(text)
        if isinstance(data, dict) and "code" in data:
            return data["code"].strip()
    except Exception:
        pass

    cleaned = re.sub(r"^```(?:\w+)?\s*\n?", "", text.strip(), flags=re.MULTILINE)
    cleaned = re.sub(r"\n?```\s*$", "", cleaned, flags=re.MULTILINE)
    return cleaned.strip()


# ---------------------------------------------------------------------------
# Provider-specific call kwargs
# ---------------------------------------------------------------------------


def _nvidia_extra_body(enable_thinking: bool = True) -> Dict[str, Any]:
    """Return extra_body kwargs for NVIDIA NIM (Qwen thinking mode)."""
    if enable_thinking:
        return {"chat_template_kwargs": {"enable_thinking": True}}
    return {}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


@retry(
    retry=retry_if_exception_type(Exception),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    reraise=True,
)
async def call_llm(
    prompt: str,
    system: str = "",
    timeout_sec: int = 60,
    seed: int | None = 42,  # Default seed for deterministic planning
    user: str | None = None,
    logprobs: bool = False,
    top_logprobs: int | None = None,
    response_model: type[BaseModel] | None = None,
) -> Dict[str, Any]:
    """
    Call the LLM with JSON response_format and return a parsed dict.
    If response_model is provided, validate the output against it.
    """
    if _llm_client is None:
        raise RuntimeError("LLM client not initialized (no API key set)")

    messages = []

    # If using a Pydantic model, inject its schema into the system prompt
    final_system = system or ""
    if response_model:
        schema_json = json.dumps(response_model.model_json_schema(), indent=2)
        final_system += (
            f"\n\n━━━ RESPONSE FORMAT ━━━\n"
            f"You MUST respond with a single valid JSON object that strictly conforms to this schema:\n"
            f"```json\n{schema_json}\n```\n\n"
            f"Rules:\n"
            f"- Output ONLY the JSON object — no markdown, no code fences, no preamble, no explanation.\n"
            f"- Every required field must be present.\n"
            f"- String values must be properly escaped.\n"
            f"- Numeric fields must be numbers, not strings."
        )

    if final_system:
        messages.append({
            "role": "system",
            "content": final_system,
        })
    messages.append({"role": "user", "content": prompt})

    log.info(
        "Calling LLM (JSON mode)",
        provider=_llm_provider,
        model=_llm_model,
        prompt_chars=len(prompt),
        seed=seed,
        user=user,
        response_model=response_model.__name__ if response_model else None
    )

    try:
        kwargs: Dict[str, Any] = {
            "model": _llm_model,
            "messages": messages,
            "temperature": 0.6,
            "max_tokens": 16384,
            "top_p": 0.95,
            "stream": False,
        }

        if seed is not None:
            kwargs["seed"] = seed
        if user is not None:
            kwargs["user"] = user

        # Use native Structured Outputs (json_schema) if a model is provided
        if response_model:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": response_model.__name__,
                    "strict": True,
                    "schema": response_model.model_json_schema()
                }
            }
        else:
            kwargs["response_format"] = {"type": "json_object"}

        if logprobs:
            kwargs["logprobs"] = True
            if top_logprobs:
                kwargs["top_logprobs"] = top_logprobs

        # NVIDIA-specific: enable thinking mode
        if _llm_provider == "nvidia":
            kwargs["extra_body"] = _nvidia_extra_body(enable_thinking=False)

        response = _llm_client.chat.completions.create(**kwargs)

        # Log reliability metadata
        fingerprint = getattr(response, "system_fingerprint", "unknown")
        log.debug("LLM Metadata", provider=_llm_provider, fingerprint=fingerprint, usage=getattr(response, "usage", {}))

        raw = response.choices[0].message.content or "{}"
        log.debug("LLM JSON response", provider=_llm_provider, chars=len(raw))
        parsed = _extract_json(raw)

        # Final safety validation
        if response_model:
            try:
                validated = response_model.model_validate(parsed)
                parsed = validated.model_dump()
            except ValidationError as ve:
                log.warning("LLM response failed schema validation", error=str(ve))
                raise

        log.info("LLM JSON parsed", keys=list(parsed.keys()), provider=_llm_provider, fingerprint=fingerprint)
        return parsed
    except Exception as exc:
        # Fallback for models that don't support json_schema or strict mode
        if any(msg in str(exc).lower() for msg in ["response_format", "json_schema", "strict"]):
            log.warning("Strict JSON schema not supported, falling back to json_object", provider=_llm_provider)
            fallback_kwargs: Dict[str, Any] = {
                "model": _llm_model,
                "messages": messages,
                "temperature": 0.6,
                "max_tokens": 16384,
                "top_p": 0.95,
                "stream": False,
                "response_format": {"type": "json_object"},
            }
            if seed is not None:
                fallback_kwargs["seed"] = seed
            if user is not None:
                fallback_kwargs["user"] = user
            if _llm_provider == "nvidia":
                fallback_kwargs["extra_body"] = _nvidia_extra_body(enable_thinking=False)

            try:
                response = _llm_client.chat.completions.create(**fallback_kwargs)
                raw = response.choices[0].message.content or "{}"
                return _extract_json(raw)
            except Exception as fallback_exc:
                log.warning(
                    "LLM JSON fallback failed, using stub plan",
                    provider=_llm_provider,
                    error=str(fallback_exc),
                )
                raise RuntimeError("LLM JSON fallback failed") from fallback_exc
        log.warning("LLM JSON call failed", provider=_llm_provider, error=str(exc))
        raise RuntimeError(f"LLM JSON call failed: {exc}") from exc


@retry(
    retry=retry_if_exception_type(Exception),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    reraise=True,
)
async def call_llm_text(
    prompt: str,
    system: str = "",
    renderer: str = "",
    output_path: str = "",
    seed: int | None = None,
    user: str | None = None,
) -> str:
    """
    Call the LLM in streaming mode and return the full response as a string (code).
    Used for renderer code generation.
    """
    if _llm_client is None:
        raise RuntimeError("LLM client not initialized (no API key set)")

    messages = []
    # Wrap code output in JSON for reliability
    system_instr = (
        (system or "") +
        "\n\n━━━ RESPONSE FORMAT ━━━\n"
        "Respond ONLY with a JSON object in this exact shape:\n"
        '{"code": "<complete Python code as a single escaped string>"}\n\n'
        "- The \"code\" value must be the complete, runnable Python script.\n"
        "- No markdown fences inside the code string.\n"
        "- Escape all special characters properly for valid JSON.\n"
        "- No other keys, no preamble, no explanation."
    )
    messages.append({"role": "system", "content": system_instr})
    messages.append({"role": "user", "content": prompt})

    log.info(
        "Calling LLM (streaming/code/JSON)",
        provider=_llm_provider,
        model=_llm_model,
        renderer=renderer,
        seed=seed,
        user=user
    )

    kwargs: Dict[str, Any] = {
        "model": _llm_model,
        "messages": messages,
        "temperature": 0.6,
        "max_tokens": 16384,
        "top_p": 0.95,
        "stream": True,
        "stop": None,
        "response_format": {"type": "json_object"},
    }

    if seed is not None:
        kwargs["seed"] = seed
    if user is not None:
        kwargs["user"] = user
    if _llm_provider == "nvidia":
        kwargs["extra_body"] = _nvidia_extra_body(enable_thinking=False)

    try:
        stream = _llm_client.chat.completions.create(**kwargs)

        result = ""
        for chunk in stream:
            if chunk.choices:
                result += chunk.choices[0].delta.content or ""

        code = _strip_code_fences(result)
        log.info("LLM code received", provider=_llm_provider, renderer=renderer, chars=len(code))
        return code
    except Exception as exc:
        log.warning("LLM code generation failed", provider=_llm_provider, renderer=renderer, error=str(exc))
        raise RuntimeError(f"LLM code generation failed: {exc}") from exc
