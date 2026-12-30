"""Controllable UTC clock for Stage 0.3 offline tests.

FixedClock holds a fixed UTC time that advances only when the test advances it.
`patch_module` monkeypatches any attribute on any module object (e.g. `config.utc_now`,
or a module-level `datetime` reference used as `module.datetime.now(...)`), restoring
it on exit so the rest of the process keeps wall-clock time.
"""

from __future__ import annotations

import contextlib
from datetime import datetime, timezone, timedelta


class FixedClock:
    """Fixed, monotonically-controlled UTC time."""

    def __init__(self, year: int = 2024, month: int = 1, day: int = 1,
                 hour: int = 0, minute: int = 0, second: int = 0) -> None:
        self._now = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)

    def utc_now(self) -> datetime:
        """Return the current fixed UTC time."""
        return self._now

    def advance(self, seconds: float = 0, hours: float = 0, days: float = 0) -> datetime:
        """Move the clock forward and return the new time."""
        self._now += timedelta(seconds=seconds, hours=hours, days=days)
        return self._now

    def rewind(self, seconds: float = 0, hours: float = 0, days: float = 0) -> datetime:
        """Move the clock backward and return the new time."""
        self._now -= timedelta(seconds=seconds, hours=hours, days=days)
        return self._now

    def isoformat(self) -> str:
        return self._now.isoformat()


class _StubDatetime:
    """Stand-in `datetime` for modules that call `datetime.datetime.now(tz)`.

    `now(tz)` returns the clock's fixed time converted to `tz`; other constructors
    delegate to the real datetime so `fromisoformat` / `strptime` keep working.
    """

    _instance = None

    def __init__(self, clock: FixedClock) -> None:
        self._clock = clock

    def __new__(cls, *args, **kwargs):
        if len(args) == 1 and isinstance(args[0], FixedClock) and not kwargs:
            return super().__new__(cls)
        from datetime import datetime as _real
        return _real(*args, **kwargs)

    @classmethod
    def now(cls, tz=None):
        from datetime import datetime as _real
        if cls._instance is None:
            return _real.now(tz)
        fixed = cls._instance._clock.utc_now()
        return fixed if tz is None else fixed.astimezone(tz)

    @classmethod
    def fromisoformat(cls, value):
        from datetime import datetime as _real
        return _real.fromisoformat(value)

    @classmethod
    def strptime(cls, value, fmt):
        from datetime import datetime as _real
        return _real.strptime(value, fmt)


@contextlib.contextmanager
def patch_module(module, **name_values):
    """Set `name = value` on `module`; restore previous state on exit."""
    sentinel = object()
    originals = {}
    for name, value in name_values.items():
        originals[name] = (sentinel, getattr(module, name, sentinel))
        setattr(module, name, value)
    try:
        yield
    finally:
        for name, (sentinel, original) in originals.items():
            if original is sentinel:
                delattr(module, name)
            else:
                setattr(module, name, original)


def patch_config_clock(config_module, clock: FixedClock):
    """Patch a config-like module's `utc_now`/`utc_now_iso` to the fixed clock."""
    return patch_module(
        config_module,
        utc_now=clock.utc_now,
        utc_now_iso=lambda: clock.utc_now().isoformat(),
    )


@contextlib.contextmanager
def patch_module_datetime(module, clock: FixedClock):
    """Patch module-level `datetime` so `module.datetime.now(timezone.utc)` is fixed."""
    stub = _StubDatetime(clock)
    prev = _StubDatetime._instance
    _StubDatetime._instance = stub
    try:
        with patch_module(module, datetime=stub):
            yield
    finally:
        _StubDatetime._instance = prev
