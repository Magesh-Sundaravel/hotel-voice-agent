"""Tests for remembering a live call's language between tool webhooks."""

import pytest

from src.voice.call_language import as_language, known_language, remember_language


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("en", "en"),
        ("it", "it"),
        ("en-GB", "en"),
        ("Italian", "it"),
        ("inglese", "en"),
        ("fr", None),
    ],
)
def test_codes_and_names_map_to_it_or_en(value: str, expected: str | None) -> None:
    """ElevenLabs' codes and names map to it/en; other languages are ignored."""
    assert as_language(value) == expected


def test_the_call_keeps_its_latest_language() -> None:
    """Once a tool names the language, later webhooks of the call use it."""
    remember_language("conv-lang", "it")
    remember_language("conv-lang", "en")

    assert known_language("conv-lang") == "en"


def test_an_unknown_call_id_is_never_remembered() -> None:
    """Without a call id every call would share one language."""
    remember_language("unknown", "en")

    assert known_language("unknown") is None
