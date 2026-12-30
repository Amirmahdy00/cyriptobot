"""Thin proxy wrapper delegating to crypto_core.proxy."""

from __future__ import annotations

import atexit
import subprocess
import sys
import time

from config import BotConfig, get_config
from crypto_core.paths import get_temp_xray_config_path
from crypto_core.proxy import (
    _is_child_alive,
    _is_port_occupied,
    can_reach_google as _core_can_reach_google,
    ensure_llm_proxy as _core_ensure_llm_proxy,
    prepare_temp_config as _core_prepare_temp_config,
    stop_proxy as _core_stop_proxy,
)

_XRAY_PROC = None
_ACTIVE_PROXY_URL = None


def stop_proxy() -> None:
    _core_stop_proxy(state=sys.modules[__name__])


atexit.register(stop_proxy)


def _can_reach_google(proxy_url: str | None, timeout_sec: float | None = None) -> bool:
    if timeout_sec is None:
        timeout_sec = get_config().proxy_check_timeout_sec
    return _core_can_reach_google(proxy_url, timeout_sec=timeout_sec)


def _prepare_temp_config(src_path: str, out_path: str, port: int | None = None) -> None:
    if port is None:
        port = get_config().bot_proxy_port
    _core_prepare_temp_config(src_path, out_path, port=port)


def ensure_llm_proxy(cfg: BotConfig | None = None) -> str | None:
    cfg = cfg or get_config()
    return _core_ensure_llm_proxy(
        cfg,
        state=sys.modules[__name__],
        reach_fn=_can_reach_google,
        popen_fn=subprocess.Popen,
        sleep_fn=time.sleep,
    )
