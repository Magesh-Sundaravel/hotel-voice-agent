"""The language of a live call: Italian or English.

No ElevenLabs variable carries it (docs/external/elevenlabs.md, section 5). Tools
that take a `language` argument name it; the webhooks remember it per call_id so
later tool calls of the same call can read it back. Kept in memory and bounded:
a restart forgets it and falls back to the default.
"""

from collections import OrderedDict
from typing import Literal

Language = Literal["it", "en"]

_MAX_CALLS = 10_000
_known: OrderedDict[str, Language] = OrderedDict()


def as_language(value: object) -> Language | None:
    """Map 'it', 'it-IT', 'Italian', 'en', 'en-GB', 'English', 'inglese' and the like."""
    text = str(value).strip().lower()
    if text.startswith("it"):
        return "it"
    if text.startswith(("en", "ingl")):
        return "en"
    return None


def remember_language(call_id: str, language: Language) -> None:
    """Store a call's language; "unknown" (no X-Call-Id) is never stored."""
    if call_id == "unknown":
        return
    _known[call_id] = language
    _known.move_to_end(call_id)
    if len(_known) > _MAX_CALLS:
        _known.popitem(last=False)


def known_language(call_id: str) -> Language | None:
    """Return the language stored for a call, if any."""
    return _known.get(call_id)
