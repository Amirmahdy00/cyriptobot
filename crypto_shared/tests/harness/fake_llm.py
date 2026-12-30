"""Scripted Fake LLM for Stage 0.3 offline tests.

Zero tokens, zero network. Supported scripted outcomes:
    valid       - returns a well-formed JSON response text
    malformed   - returns text that is not valid JSON
    empty       - returns an empty response text
    429         - raises (rate limit / quota exhausted)
    503         - raises (transient service unavailable)
    timeout     - raises TimeoutError (request timed out)
    auth_error  - raises (401 / 403 authentication failure)

Deterministic fake embeddings are also provided for memory-path tests.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Iterable


class FakeLLMError(RuntimeError):
    """Raised by the fake LLM for scripted error outcomes (429/503/auth_error)."""


VALID_OUTCOMES = ("valid", "malformed", "empty", "429", "503", "timeout", "auth_error")


class FakeLLMResponse:
    """Minimal stand-in for a google-genai response object (has .text)."""

    def __init__(self, text: str) -> None:
        self.text = text


class FakeLLMClient:
    """A callable fake LLM with a scripted queue of outcomes.

    Example
    -------
    fake = FakeLLMClient(["valid", "429", "auth_error"])
    resp = fake.generate_content("model", "prompt")   # valid
    fake.generate_content("model", "prompt")          # raises FakeLLMError("429 ...")
    """

    def __init__(self, script: Iterable[str] | None = None) -> None:
        self.script = list(script) if script is not None else ["valid"]
        self.calls: list[tuple] = []
        self.total_tokens = 0

    def generate_content(self, model: str, contents: str, config: dict | None = None) -> FakeLLMResponse:
        self.calls.append((model, contents, config))
        if not self.script:
            outcome = "valid"
        else:
            outcome = self.script.pop(0)
        if outcome not in VALID_OUTCOMES:
            raise ValueError(f"Unknown fake LLM outcome: {outcome!r}")

        if outcome == "valid":
            return FakeLLMResponse('{"ok": true, "action": "HOLD"}')
        if outcome == "malformed":
            return FakeLLMResponse("{ this is not valid json }")
        if outcome == "empty":
            return FakeLLMResponse("")
        if outcome == "429":
            raise FakeLLMError("429 quota exceeded: rate limit reached")
        if outcome == "503":
            raise FakeLLMError("503 service unavailable: transient backend error")
        if outcome == "timeout":
            raise TimeoutError("request to model timed out")
        if outcome == "auth_error":
            raise FakeLLMError("401 invalid credentials: authentication failure")
        raise AssertionError(outcome)  # pragma: no cover

    def embed_content(
        self,
        model: str,
        contents: str,
        config: dict | None = None,
        *,
        cfg: dict | None = None,
    ) -> SimpleNamespace:
        """Deterministic fake embedding: same text -> same vector."""
        effective_cfg = config if config is not None else cfg
        self.calls.append(("embed", model, contents, effective_cfg))
        vector = self._deterministic_vector(contents)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=vector)])

    @staticmethod
    def _deterministic_vector(text: str, dim: int = 8) -> list[float]:
        """Content-addressable pseudo-random unit vector (pure Python, offline)."""
        digest = 0
        for i, ch in enumerate(text.encode("utf-8")):
            digest = ((digest * 31) + ch) % 1_000_003
        vector = [((digest * (i + 1) * 17 + 13) % 1000) / 1000.0 - 0.5 for i in range(dim)]
        norm = sum(v * v for v in vector) ** 0.5 or 1.0
        return [round(v / norm, 6) for v in vector]
