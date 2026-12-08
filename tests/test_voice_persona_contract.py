"""Tests for the voice-persona contract in turnstone.core.voice_config.

A voice session is a coordinator created with the ``voice`` persona.  The
spawn caps and the child-model default key off that one name, so the name and
the settings are pinned here before the slices that consume them are built.
Memory is deliberately not persona-scoped: a voice coordinator uses the same
scopes as an interactive session, so the retired ``VOICE_MEMORY_SCOPE``
constant must not come back.
"""

from __future__ import annotations

import pytest

from turnstone.core.settings_registry import validate_key, validate_value
from turnstone.core.voice_config import (
    VOICE_DOCS_URL,
    VOICE_PERSONA,
    is_voice_persona,
)


def test_names_are_fixed() -> None:
    assert VOICE_PERSONA == "voice"


def test_retired_memory_scope_constant_is_gone() -> None:
    import turnstone.core.voice_config as voice_config

    assert not hasattr(voice_config, "VOICE_MEMORY_SCOPE")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("voice", True),
        ("Voice", True),
        (" voice ", True),
        ("orchestrator", False),
        ("", False),
        (None, False),
        ("voice2", False),
    ],
)
def test_is_voice_persona(name: str | None, expected: bool) -> None:
    assert is_voice_persona(name) is expected


def test_max_agents_per_turn_setting() -> None:
    d = validate_key("coordinator.voice_max_agents_per_turn")
    assert (d.type, d.section, d.default) == ("int", "coordinator", 1)
    assert (d.min_value, d.max_value) == (0, 10)
    assert d.help and d.reference_url.startswith(VOICE_DOCS_URL + "#")
    with pytest.raises(ValueError):
        validate_value("coordinator.voice_max_agents_per_turn", "11")


def test_max_requested_agents_setting() -> None:
    d = validate_key("coordinator.voice_max_requested_agents")
    assert (d.type, d.section, d.default) == ("int", "coordinator", 4)
    assert (d.min_value, d.max_value) == (0, 10)
    assert d.help and d.reference_url.startswith(VOICE_DOCS_URL + "#")
    with pytest.raises(ValueError):
        validate_value("coordinator.voice_max_requested_agents", "11")


def test_max_requested_agents_help_says_what_zero_does() -> None:
    """Zero stops a named count from widening the turn.  It does not refuse a
    flagged spawn that fits the normal cap; only a normal cap of 0 does."""
    text = validate_key("coordinator.voice_max_requested_agents").help
    assert "refuse explicit-request spawns" not in text
    assert "never widens" in text
    assert "still run" in text


def test_child_model_setting() -> None:
    d = validate_key("coordinator.voice_child_model")
    # Empty by default, like every other model-role setting: a default that
    # names an alias fails every unnamed voice spawn on a deployment without it.
    assert (d.type, d.section, d.default) == ("str", "coordinator", "")
    assert d.help and d.reference_url.startswith(VOICE_DOCS_URL + "#")


def test_voice_model_role_settings() -> None:
    """The two Voice roles sit beside their Coordinator counterparts and use
    the same value shapes, so the Models → Roles row can be a straight copy."""
    model = validate_key("coordinator.voice_model_alias")
    assert (model.type, model.section, model.default) == ("str", "coordinator", "")
    assert model.help
    assert model.reference_url == VOICE_DOCS_URL + "#voice-model-role"

    effort = validate_key("coordinator.voice_reasoning_effort")
    assert (effort.type, effort.section, effort.default) == ("str", "coordinator", "")
    assert effort.help
    assert effort.reference_url == VOICE_DOCS_URL + "#voice-reasoning-effort"
    # Same choices as the Coordinator effort role: empty is "use Coordinator",
    # and the literal values match the shared effort vocabulary.
    assert effort.choices == [
        "",
        "none",
        "minimal",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    validate_value("coordinator.voice_reasoning_effort", "high")
    with pytest.raises(ValueError):
        validate_value("coordinator.voice_reasoning_effort", "extreme")
