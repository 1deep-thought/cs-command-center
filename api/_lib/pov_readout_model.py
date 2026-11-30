"""Asks the language model for the readout summary. The only place that talks to it.

The key is read from the environment (ANTHROPIC_API_KEY) and never logged. Without a key
`writer()` returns None and the readout uses its template.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable

from .config import POV_READOUT_MAX_TOKENS, POV_READOUT_MODEL, POV_READOUT_MODEL_ENV, POV_READOUT_TIMEOUT_S

log = logging.getLogger(__name__)

KEY_ENV = "ANTHROPIC_API_KEY"


def writer() -> Callable[[str, str], str] | None:
    key = os.environ.get(KEY_ENV)
    if not key:
        return None
    model = os.environ.get(POV_READOUT_MODEL_ENV) or POV_READOUT_MODEL

    def write(system: str, user: str) -> str:
        import anthropic  # lazy: importing the app never needs it

        client = anthropic.Anthropic(api_key=key, timeout=POV_READOUT_TIMEOUT_S, max_retries=0)
        try:
            message = client.messages.create(
                model=model, max_tokens=POV_READOUT_MAX_TOKENS, system=system,
                messages=[{"role": "user", "content": user}],
            )
        except Exception as exc:
            # The exception's type only: its text can carry request details.
            log.warning("readout summary: model call failed (%s)", type(exc).__name__)
            raise
        return "".join(block.text for block in message.content if getattr(block, "type", "") == "text")

    return write
