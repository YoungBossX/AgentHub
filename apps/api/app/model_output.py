"""Read a single unambiguous object from provider output or frozen evidence."""

import json
import math
from typing import Any


class AmbiguousOutput(ValueError):
    pass


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise AmbiguousOutput("Duplicate JSON key.")
    return result


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number.")
    return number


def model_object(raw: str, *, max_bytes: int | None = None, fenced=False, embedded=False) -> dict[str, Any]:
    if not isinstance(raw, str) or (max_bytes is not None and len(raw.encode()) > max_bytes):
        raise ValueError("Missing or oversized model output.")
    text = raw.strip()
    if fenced:
        lines = text.splitlines()
        if len(lines) >= 3 and lines[0] in {"```json", "```"} and lines[-1] == "```":
            text = "\n".join(lines[1:-1]).strip()

    decoder = json.JSONDecoder(object_pairs_hook=_unique, parse_constant=_finite, parse_float=_finite)
    try:
        if embedded:
            # Legacy planner replies can include prose. Decode the outer object
            # once, never a fragment of a malformed plan or a second decision.
            start = text.find("{")
            if start < 0 or text.startswith('"') or any(mark in text[:start] for mark in "[]}"):
                raise ValueError("Expected a planner object.")
            value, end = decoder.raw_decode(text, start)
            if any(mark in text[end:] for mark in "{}[]"):
                raise AmbiguousOutput("Multiple or unmatched JSON containers.")
        else:
            value = decoder.decode(text)
    except (json.JSONDecodeError, RecursionError):
        raise ValueError("Invalid model JSON.") from None
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object.")
    return value
