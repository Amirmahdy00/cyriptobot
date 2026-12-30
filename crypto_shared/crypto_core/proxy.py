"""Shared Xray / manual LLM proxy lifecycle manager."""

from __future__ import annotations

import atexit
import json
import os
import socket
import subprocess
import time
from typing import Any, Callable
import requests

from crypto_core.atomic_io import atomic_write_json
from crypto_core.paths import get_temp_xray_config_path


class _ProxyState:
    def __init__(self) -> None:
        self._XRAY_PROC: Any = None
        self._ACTIVE_PROXY_URL: str | None = None


_DEFAULT_STATE = _ProxyState()


def _is_port_occupied(port: int, host: str = "127.0.0.1") -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(0.5)
        if sock.connect_ex((host, port)) == 0:
            return True
    except OSError:
        pass
    finally:
        sock.close()

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((host, port))
        return False
    except OSError:
        return True
    finally:
        probe.close()


def _is_child_alive(proc: Any) -> bool:
    return proc is not None and proc.poll() is None


def stop_proxy(state: Any = None) -> None:
    st = state if state is not None else _DEFAULT_STATE
    proc = getattr(st, "_XRAY_PROC", None)
    if proc is not None:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        st._XRAY_PROC = None
    st._ACTIVE_PROXY_URL = None


atexit.register(stop_proxy)


def can_reach_google(proxy_url: str | None, timeout_sec: float = 6.0) -> bool:
    try:
        proxies = {"http": proxy_url, "https": proxy_url} if proxy_url else None
        s = requests.Session()
        s.trust_env = False
        resp = s.get("https://generativelanguage.googleapis.com/", proxies=proxies, timeout=timeout_sec)
        return resp.status_code in (200, 301, 302, 400, 401, 403, 404)
    except Exception:
        return False


def prepare_temp_config(src_path: str, out_path: str, port: int) -> None:
    with open(src_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    inbounds = cfg.get("inbounds", [])
    has_http_or_mixed = False
    extra_port = port + 1

    for ib in inbounds:
        proto = (ib.get("protocol") or "").lower()
        if proto in ("mixed", "http") and not has_http_or_mixed:
            ib["port"] = port
            ib["listen"] = "127.0.0.1"
            has_http_or_mixed = True
        elif proto in ("socks", "mixed", "http"):
            ib["port"] = extra_port
            ib["listen"] = "127.0.0.1"
            extra_port += 1

    if not has_http_or_mixed:
        inbounds.append(
            {
                "tag": "http-bot",
                "port": port,
                "listen": "127.0.0.1",
                "protocol": "http",
                "settings": {"allowTransparent": False},
            }
        )
        cfg["inbounds"] = inbounds

    atomic_write_json(out_path, cfg, indent=2, ensure_ascii=False)


def ensure_llm_proxy(
    cfg,
    *,
    state: Any = None,
    reach_fn: Callable[..., bool] | None = None,
    popen_fn: Callable[..., Any] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> str | None:
    st = state if state is not None else _DEFAULT_STATE
    check_google = reach_fn if reach_fn is not None else can_reach_google
    launch_proc = popen_fn if popen_fn is not None else subprocess.Popen
    sleep = sleep_fn if sleep_fn is not None else time.sleep

    active_url = getattr(st, "_ACTIVE_PROXY_URL", None)
    active_proc = getattr(st, "_XRAY_PROC", None)
    if active_url:
        if active_proc is not None and not _is_child_alive(active_proc):
            stop_proxy(state=st)
        elif check_google(active_url, timeout_sec=cfg.proxy_check_timeout_sec):
            if active_proc is None or _is_child_alive(active_proc):
                return active_url
            stop_proxy(state=st)
        else:
            stop_proxy(state=st)

    manual_proxy = cfg.llm_proxy
    if manual_proxy and check_google(manual_proxy, timeout_sec=cfg.proxy_check_timeout_sec):
        st._ACTIVE_PROXY_URL = manual_proxy
        return st._ACTIVE_PROXY_URL

    proxies_dir = str(cfg.proxies_dir)
    xray_exe = str(cfg.xray_exe_path)

    if not os.path.exists(xray_exe):
        raise FileNotFoundError(
            f"xray.exe not found at '{xray_exe}'. Copy xray.exe/geoip.dat/geosite.dat to {proxies_dir} or set XRAY_EXE_PATH in .env."
        )

    if not os.path.isdir(proxies_dir):
        raise FileNotFoundError(f"Proxies folder not found: {proxies_dir}")

    configs = sorted(
        f for f in os.listdir(proxies_dir)
        if f.lower().endswith(".json") and not f.startswith("_")
    )
    if not configs:
        raise FileNotFoundError(f"No .json config files found in {proxies_dir}")

    if _is_port_occupied(cfg.bot_proxy_port):
        raise RuntimeError(
            f"Proxy port 127.0.0.1:{cfg.bot_proxy_port} is already occupied; refusing to start Xray."
        )

    temp_cfg = str(get_temp_xray_config_path(cfg))
    proxy_url = f"http://127.0.0.1:{cfg.bot_proxy_port}"
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    for cfg_name in configs:
        stop_proxy(state=st)
        if _is_port_occupied(cfg.bot_proxy_port):
            raise RuntimeError(
                f"Proxy port 127.0.0.1:{cfg.bot_proxy_port} became occupied; refusing to start Xray."
            )
        src_path = os.path.join(proxies_dir, cfg_name)
        print(f"   [Proxy] Trying config: {cfg_name} ...")
        try:
            prepare_temp_config(src_path, temp_cfg, port=cfg.bot_proxy_port)
            proc = launch_proc(
                [xray_exe, "-c", temp_cfg],
                cwd=os.path.dirname(xray_exe),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
            )
            st._XRAY_PROC = proc
            for _ in range(5):
                if not _is_child_alive(proc):
                    break
                sleep(1)
                if (
                    _is_child_alive(proc)
                    and check_google(proxy_url, timeout_sec=cfg.proxy_check_timeout_sec)
                    and _is_child_alive(proc)
                ):
                    print(f"   [Proxy] Connected via {cfg_name} ({proxy_url})")
                    st._ACTIVE_PROXY_URL = proxy_url
                    return st._ACTIVE_PROXY_URL
        except Exception as e:
            print(f"   [Proxy] Failed {cfg_name}: {e}")

        stop_proxy(state=st)

    raise RuntimeError(f"None of the proxy configs in {proxies_dir} could connect to Google!")
