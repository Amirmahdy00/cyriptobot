"""Shared Google GenAI LLM transport wrapper (key checked only before AI calls)."""

from __future__ import annotations

import re
import time
from typing import Any, Callable, Type, TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from crypto_core.proxy import ensure_llm_proxy

T = TypeVar("T", bound=BaseModel)


def require_gemini_api_key(cfg) -> str:
    api_key = getattr(cfg, "gemini_api_key", "")
    if not api_key or "your_google" in api_key.lower():
        raise ValueError("GEMINI_API_KEY is missing or placeholder; required before AI calls.")
    return api_key


def get_client(
    cfg,
    *,
    ensure_proxy_fn: Callable[..., str | None] | None = None,
    client_cls: Any = None,
) -> genai.Client:
    api_key = require_gemini_api_key(cfg)
    proxy_fn = ensure_proxy_fn if ensure_proxy_fn is not None else ensure_llm_proxy
    make_client = client_cls if client_cls is not None else genai.Client

    active_proxy = proxy_fn(cfg=cfg)
    timeout_ms = max(1, int(round(cfg.llm_timeout_sec * 1000)))
    if active_proxy:
        http_opts = types.HttpOptions(
            api_version="v1beta",
            client_args={"proxy": active_proxy},
            timeout=timeout_ms,
        )
    else:
        http_opts = types.HttpOptions(api_version="v1beta", timeout=timeout_ms)

    return make_client(api_key=api_key, http_options=http_opts)


def extract_json_block(text: str) -> str:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    return match.group(0) if match else text


def call_agent_json(
    system_role: str,
    user_prompt: str,
    schema: Type[T],
    models: list[str] | tuple[str, ...] | None = None,
    cfg=None,
    *,
    ensure_proxy_fn: Callable[..., str | None] | None = None,
    client_cls: Any = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> tuple[T, str]:
    client = get_client(cfg=cfg, ensure_proxy_fn=ensure_proxy_fn, client_cls=client_cls)
    model_list = models or list(cfg.agent2_models)
    sleep = sleep_fn if sleep_fn is not None else time.sleep
    last_error = None

    for model_name in model_list:
        try:
            is_gemma = "gemma" in model_name.lower()
            if is_gemma:
                schema_json = schema.model_json_schema()
                combined_prompt = (
                    f"{system_role}\n\n"
                    f"Return ONLY valid JSON matching this schema, no markdown or extra text:\n"
                    f"{schema_json}\n\nInput:\n{user_prompt}"
                )
                response = client.models.generate_content(
                    model=model_name,
                    contents=combined_prompt,
                    config=types.GenerateContentConfig(temperature=0.2),
                )
                raw_json = extract_json_block(response.text)
            else:
                response = client.models.generate_content(
                    model=model_name,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_role,
                        temperature=0.2,
                        response_mime_type="application/json",
                        response_schema=schema,
                    ),
                )
                raw_json = response.text

            parsed = schema.model_validate_json(raw_json)
            return parsed, model_name

        except Exception as e:
            err_str = str(e).lower()
            last_error = e
            if any(c in err_str for c in ["429", "resource_exhausted", "503", "404", "not found", "quota"]):
                print(f"   [Fallback] {model_name}: {str(e)[:220]}")
                sleep(1)
                continue
            print(f"   [Retry/Fallback] Error on {model_name}: {e}")
            sleep(1)

    raise RuntimeError(f"All models failed. Last error: {last_error}")


def get_embedding(
    text: str,
    cfg=None,
    *,
    ensure_proxy_fn: Callable[..., str | None] | None = None,
    client_cls: Any = None,
) -> list[float] | None:
    client = get_client(cfg=cfg, ensure_proxy_fn=ensure_proxy_fn, client_cls=client_cls)
    for emb_model in cfg.embedding_models:
        try:
            res = client.models.embed_content(
                model=emb_model,
                contents=text,
                config=types.EmbedContentConfig(output_dimensionality=768),
            )
            if res.embeddings and res.embeddings[0].values:
                return list(res.embeddings[0].values)
        except Exception as e:
            print(f"   [Embedding fallback] {emb_model}: {e}")
    return None
