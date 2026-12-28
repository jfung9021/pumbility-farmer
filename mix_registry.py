"""Validated Pump It Up mix definitions shared by sync and analysis code."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MixSpec:
    key: str
    api_value: str
    label: str
    slug: str

    def as_payload(self) -> dict[str, str]:
        return {
            "key": self.key,
            "apiValue": self.api_value,
            "label": self.label,
        }


PHOENIX2 = MixSpec("phoenix2", "Phoenix2", "Phoenix 2", "phoenix2")
DEFAULT_MIX_KEY = PHOENIX2.key


def resolve_mix(value: Any = None) -> MixSpec:
    """Validate a request selector. Only omission selects the default."""
    if value is None or value == PHOENIX2:
        return PHOENIX2
    if isinstance(value, str) and value.strip() in (PHOENIX2.key, PHOENIX2.api_value):
        return PHOENIX2
    raise ValueError("Unsupported mix. Expected phoenix2.")
