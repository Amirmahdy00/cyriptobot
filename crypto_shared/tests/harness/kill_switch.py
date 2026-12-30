r"""Offline kill switch for Stage 0.3 tests.

Fail loudly on any forbidden escape: non-loopback socket connects, DNS lookups,
external process launches (Xray or otherwise), attempts to open a real
PAPER bot_data.db, and reads of real `.env` files under bot directories.
All guards are installed only inside an `OfflineGuard` context manager so the
rest of the suite (and the harness subprocess runner) can still spawn
controlled subprocesses and hash real DB files with certutil.
"""

from __future__ import annotations

import builtins
import contextlib
import io
import socket
import sqlite3
import subprocess
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import unquote, urlparse

from crypto_core.paths import resolve_workspace_root

WORKSPACE_ROOT = resolve_workspace_root()
SWING_DIR = (WORKSPACE_ROOT / "crypto_ai_bot").resolve()
INTRADAY_DIR = (WORKSPACE_ROOT / "crypto_intraday_bot").resolve()
SWING_PAPER_DB = (SWING_DIR / "bot_data.db").resolve()
INTRADAY_PAPER_DB = (INTRADAY_DIR / "bot_data.db").resolve()
REAL_PAPER_DBS = (SWING_PAPER_DB, INTRADAY_PAPER_DB)
BOT_DIRS = (SWING_DIR, INTRADAY_DIR)
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")


class OfflineBlockedError(RuntimeError):
    """Raised by the offline guard when a forbidden operation is attempted."""


def _is_loopback_host(host: Optional[str]) -> bool:
    if host is None:
        return False
    return str(host).strip().lower() in LOOPBACK_HOSTS


def _extract_db_path(path_value) -> Optional[Path]:
    if path_value is None:
        return None
    raw = str(path_value).strip()
    if not raw or raw == ":memory:":
        return None
    if raw.lower().startswith("file:"):
        parsed = urlparse(raw)
        uri_path = unquote(parsed.path or "")
        # On Windows, file:///D:/foo/bar parses with a leading slash before drive letter.
        if len(uri_path) >= 3 and uri_path[0] == "/" and uri_path[2] == ":":
            uri_path = uri_path[1:]
        raw = uri_path or raw[5:].split("?", 1)[0]
    try:
        return Path(raw).resolve()
    except (OSError, ValueError):
        return None


def _is_real_paper_db(path_value) -> bool:
    resolved = _extract_db_path(path_value)
    if resolved is None:
        return False
    return resolved in REAL_PAPER_DBS


def _is_dotenv_under_bot(file_name) -> bool:
    if file_name is None or isinstance(file_name, int):
        return False
    try:
        resolved = Path(os_fspath_safe(file_name)).resolve()
    except (OSError, ValueError, TypeError):
        return False
    if resolved.name.lower() != ".env":
        return False
    return any(resolved.is_relative_to(bot_dir) for bot_dir in BOT_DIRS)


def os_fspath_safe(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="ignore")
    return str(value)


class OfflineGuard:
    """Context manager that installs loud offline guards.

    Parameters
    ----------
    block_env_reads:
        Block opening real `.env` files inside the bot directories (default True).
    """

    def __init__(self, block_env_reads: bool = True) -> None:
        self.block_env_reads = block_env_reads
        self._orig_socket_connect = socket.socket.connect
        self._orig_socket_connect_ex = socket.socket.connect_ex
        self._orig_create_connection = socket.create_connection
        self._orig_getaddrinfo = socket.getaddrinfo
        self._orig_gethostbyname = socket.gethostbyname
        self._orig_gethostbyname_ex = socket.gethostbyname_ex
        self._orig_popen = subprocess.Popen
        self._orig_sqlite_connect = sqlite3.connect
        self._orig_builtins_open = builtins.open
        self._orig_io_open = io.open

    def __enter__(self) -> "OfflineGuard":
        guard = self
        orig_connect = self._orig_socket_connect
        orig_connect_ex = self._orig_socket_connect_ex
        orig_create_connection = self._orig_create_connection
        orig_getaddrinfo = self._orig_getaddrinfo
        orig_gethostbyname = self._orig_gethostbyname
        orig_gethostbyname_ex = self._orig_gethostbyname_ex
        orig_sqlite_connect = self._orig_sqlite_connect
        orig_builtins_open = self._orig_builtins_open
        orig_io_open = self._orig_io_open

        # Plain functions (not bound methods) so socket.socket descriptor binding passes `sock`.
        def _guarded_connect(sock: socket.socket, address):
            host = address[0] if isinstance(address, tuple) and address else str(address)
            if not _is_loopback_host(host):
                raise OfflineBlockedError(
                    f"Offline kill switch: non-loopback socket.connect to {address!r} is forbidden"
                )
            return orig_connect(sock, address)

        def _guarded_connect_ex(sock: socket.socket, address):
            host = address[0] if isinstance(address, tuple) and address else str(address)
            if not _is_loopback_host(host):
                raise OfflineBlockedError(
                    f"Offline kill switch: non-loopback socket.connect_ex to {address!r} is forbidden"
                )
            return orig_connect_ex(sock, address)

        def _guarded_create_connection(address, *args, **kwargs):
            host = address[0] if isinstance(address, tuple) and address else str(address)
            if not _is_loopback_host(host):
                raise OfflineBlockedError(
                    f"Offline kill switch: create_connection to {address!r} is forbidden"
                )
            return orig_create_connection(address, *args, **kwargs)

        def _guarded_getaddrinfo(host, *args, **kwargs):
            if not _is_loopback_host(host):
                raise OfflineBlockedError(
                    f"Offline kill switch: DNS lookup via getaddrinfo({host!r}, ...) is forbidden"
                )
            return orig_getaddrinfo(host, *args, **kwargs)

        def _guarded_gethostbyname(host: str):
            if not _is_loopback_host(host):
                raise OfflineBlockedError(
                    f"Offline kill switch: DNS lookup via gethostbyname({host!r}) is forbidden"
                )
            return orig_gethostbyname(host)

        def _guarded_gethostbyname_ex(host: str):
            if not _is_loopback_host(host):
                raise OfflineBlockedError(
                    f"Offline kill switch: DNS lookup via gethostbyname_ex({host!r}) is forbidden"
                )
            return orig_gethostbyname_ex(host)

        def _guarded_popen(command, *args, **kwargs):
            raise OfflineBlockedError(
                f"Offline kill switch: subprocess.Popen({command!r}) is forbidden while the guard is active"
            )

        def _guarded_sqlite_connect(database, *args, **kwargs):
            if _is_real_paper_db(database):
                raise OfflineBlockedError(
                    f"Offline kill switch: opening real PAPER database {database!r} is forbidden"
                )
            return orig_sqlite_connect(database, *args, **kwargs)

        def _guarded_builtins_open(file, *args, **kwargs):
            if guard.block_env_reads and _is_dotenv_under_bot(file):
                raise OfflineBlockedError(
                    f"Offline kill switch: reading .env file {file!r} is forbidden"
                )
            return orig_builtins_open(file, *args, **kwargs)

        def _guarded_io_open(file, *args, **kwargs):
            if guard.block_env_reads and _is_dotenv_under_bot(file):
                raise OfflineBlockedError(
                    f"Offline kill switch: reading .env file {file!r} is forbidden"
                )
            return orig_io_open(file, *args, **kwargs)

        socket.socket.connect = _guarded_connect
        socket.socket.connect_ex = _guarded_connect_ex
        socket.create_connection = _guarded_create_connection
        socket.getaddrinfo = _guarded_getaddrinfo
        socket.gethostbyname = _guarded_gethostbyname
        socket.gethostbyname_ex = _guarded_gethostbyname_ex
        subprocess.Popen = _guarded_popen
        sqlite3.connect = _guarded_sqlite_connect
        if self.block_env_reads:
            builtins.open = _guarded_builtins_open
            io.open = _guarded_io_open
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        socket.socket.connect = self._orig_socket_connect
        socket.socket.connect_ex = self._orig_socket_connect_ex
        socket.create_connection = self._orig_create_connection
        socket.getaddrinfo = self._orig_getaddrinfo
        socket.gethostbyname = self._orig_gethostbyname
        socket.gethostbyname_ex = self._orig_gethostbyname_ex
        subprocess.Popen = self._orig_popen
        sqlite3.connect = self._orig_sqlite_connect
        if self.block_env_reads:
            builtins.open = self._orig_builtins_open
            io.open = self._orig_io_open
        return False


def assert_blocked(fn: Callable, *args, **kwargs) -> None:
    """Call `fn(*args, **kwargs)` inside OfflineGuard; it must raise OfflineBlockedError.

    Supports both zero-arg lambdas (`lambda: socket.getaddrinfo(...)`) and
    direct module function references (`socket.getaddrinfo`) by re-resolving
    patched module attributes inside the active guard.
    """
    with OfflineGuard() as guard:
        target = fn
        if fn is guard._orig_create_connection:
            target = socket.create_connection
        elif fn is guard._orig_getaddrinfo:
            target = socket.getaddrinfo
        elif fn is guard._orig_gethostbyname:
            target = socket.gethostbyname
        elif fn is guard._orig_gethostbyname_ex:
            target = socket.gethostbyname_ex
        elif fn is guard._orig_popen:
            target = subprocess.Popen
        elif fn is guard._orig_sqlite_connect:
            target = sqlite3.connect

        try:
            target(*args, **kwargs)
        except OfflineBlockedError:
            return
    raise AssertionError(f"Expected {OfflineBlockedError.__name__} for {fn!r}{args}")


def assert_allowed(fn: Callable, *args, **kwargs):
    """Call `fn(*args, **kwargs)` inside OfflineGuard; no OfflineBlockedError allowed."""
    with OfflineGuard() as guard:
        target = fn
        if fn is guard._orig_create_connection:
            target = socket.create_connection
        elif fn is guard._orig_getaddrinfo:
            target = socket.getaddrinfo
        elif fn is guard._orig_gethostbyname:
            target = socket.gethostbyname
        elif fn is guard._orig_gethostbyname_ex:
            target = socket.gethostbyname_ex
        elif fn is guard._orig_popen:
            target = subprocess.Popen
        elif fn is guard._orig_sqlite_connect:
            target = sqlite3.connect
        return target(*args, **kwargs)


@contextlib.contextmanager
def env_read_guard():
    """Shorthand guard that also blocks .env reads inside bot directories."""
    with OfflineGuard(block_env_reads=True):
        yield
