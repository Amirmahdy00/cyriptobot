"""Thin LLM client wrapper delegating to crypto_core.llm_transport."""

from __future__ import annotations

import time
from typing import Type, TypeVar

from google import genai
from pydantic import BaseModel

from config import BotConfig, get_config
from crypto_core.llm_transport import (
    call_agent_json as _core_call_agent_json,
    extract_json_block as _extract_json_block,
    get_client as _core_get_client,
    get_embedding as _core_get_embedding,
)
from proxy_manager import ensure_llm_proxy

T = TypeVar("T", bound=BaseModel)


def get_client(cfg: BotConfig | None = None) -> genai.Client:
    cfg = cfg or get_config()
    return _core_get_client(
        cfg=cfg,
        ensure_proxy_fn=ensure_llm_proxy,
        client_cls=genai.Client,
    )


def call_agent_json(
    system_role: str,
    user_prompt: str,
    schema: Type[T],
    models: list[str] | tuple[str, ...] | None = None,
    cfg: BotConfig | None = None,
) -> tuple[T, str]:
    cfg = cfg or get_config()
    return _core_call_agent_json(
        system_role=system_role,
        user_prompt=user_prompt,
        schema=schema,
        models=models,
        cfg=cfg,
        ensure_proxy_fn=ensure_llm_proxy,
        client_cls=genai.Client,
        sleep_fn=time.sleep,
    )


def get_embedding(text: str, cfg: BotConfig | None = None) -> list[float] | None:
    cfg = cfg or get_config()
    return _core_get_embedding(
        text=text,
        cfg=cfg,
        ensure_proxy_fn=ensure_llm_proxy,
        client_cls=genai.Client,
    )
