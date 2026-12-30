r"""Deterministic offline fixtures for Stage 0.3 tests.

Files live under `crypto_shared/tests/fixtures/`:
    swing_ohlcv_1d.json        - 140 daily OHLCV bars (BTC/USDT), seeded random walk
    intraday_ohlcv_15m.json    - 200 15-minute OHLCV bars
    intraday_ohlcv_1h.json     - 200 1-hour OHLCV bars
    intraday_ohlcv_4h.json     - 200 4-hour OHLCV bars
    fear_and_greed.json        - deterministic Fear & Greed payload
    rss_sample.xml             - deterministic RSS feed with crypto headlines

Loading is pure local file I/O: zero network, zero tokens.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"

SWING_OHLCV_1D = "swing_ohlcv_1d.json"
INTRADAY_OHLCV_15M = "intraday_ohlcv_15m.json"
INTRADAY_OHLCV_1H = "intraday_ohlcv_1h.json"
INTRADAY_OHLCV_4H = "intraday_ohlcv_4h.json"
FEAR_AND_GREED = "fear_and_greed.json"
RSS_SAMPLE = "rss_sample.xml"


def _fixture_path(name: str) -> Path:
    path = FIXTURES_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"Fixture not found: {path}")
    return path


def load_json(name: str):
    return json.loads(_fixture_path(name).read_text(encoding="utf-8"))


def load_ohlcv_df(name: str) -> pd.DataFrame:
    """Load a fixture into a DataFrame shaped like production fetch_ohlcv_df output."""
    data = load_json(name)
    rows = data["rows"]
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["datetime"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df.attrs["exchange"] = data.get("exchange", "fixture")
    return df


def load_fear_and_greed() -> dict:
    data = load_json(FEAR_AND_GREED)
    return {
        "value": int(data["data"][0]["value"]),
        "classification": data["data"][0]["value_classification"],
    }


def load_rss_items(name: str = RSS_SAMPLE) -> list[dict]:
    root = ET.parse(_fixture_path(name)).getroot()
    items = []
    for item in root.findall(".//item"):
        items.append(
            {
                "title": (item.findtext("title") or "").strip(),
                "summary": (item.findtext("description") or item.findtext("summary") or "").strip(),
                "link": (item.findtext("link") or "").strip(),
            }
        )
    return items
