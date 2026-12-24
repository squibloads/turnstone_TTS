"""Tests for the voice persona seed (migration ``dt_voice_persona`` and ``personas/voice.md``).

A voice session is a coordinator created with the ``voice`` persona (see
``turnstone.core.voice_config``).  The persona shelf is data, so these tests
drive the real migration against an isolated SQLite database and then resolve
through the same code paths a server uses: ``resolve_persona_for_kind`` for
eligibility and ``snapshot_from_persona`` for the BASE text a workstream
freezes at creation.  The prompt file is checked for the voice-specific rules
that keep a spoken turn brief and stop an aside from starting an agent.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from turnstone.core.personas import resolve_persona_for_kind, snapshot_from_persona
from turnstone.core.storage._sqlite import SQLiteBackend
from turnstone.core.voice_config import VOICE_PERSONA
from turnstone.prompts import load_persona_prompt

_MIGRATIONS_DIR = str(
    Path(__file__).resolve().parent.parent / "turnstone" / "core" / "storage" / "migrations"
)
_VOICE_PROMPT = (
    Path(__file__).resolve().parent.parent / "turnstone" / "prompts" / "personas" / "voice.md"
)


def _alembic_cfg(db_path: Path) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", _MIGRATIONS_DIR)
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


def _resolve(db_path: Path, name: str, kind: str) -> tuple[dict[str, Any] | None, str]:
    """Resolve through the real storage backend, as the create paths do."""
    with contextlib.closing(SQLiteBackend(str(db_path), create_tables=False)) as storage:
        return resolve_persona_for_kind(storage, name, kind)


def _persona_names(db_path: Path) -> set[str]:
    engine = sa.create_engine(f"sqlite:///{db_path}")
    try:
        with engine.connect() as conn:
            return {
                str(row[0]) for row in conn.execute(sa.text("SELECT name FROM personas")).fetchall()
            }
    finally:
        engine.dispose()


class TestVoicePersonaSeed:
    def test_seeded_as_an_unrestricted_coordinator(self, tmp_path: Path) -> None:
        db_path = tmp_path / "voice-seed.db"
        command.upgrade(_alembic_cfg(db_path), "dt_voice_persona")

        row, err = _resolve(db_path, VOICE_PERSONA, "coordinator")
        assert err == ""
        assert row is not None
        assert row["name"] == "voice"
        assert row["display_name"] == "Voice"
        assert row["description"]
        # File-backed built-in: the prose lives in the repo, not the row.
        assert row["base_prompt"] is None
        assert row["base_prompt_file"] == "voice.md"
        # Voice keeps every coordinator capability: unrestricted tools, MCP
        # and memory on, exactly like orchestrator.
        assert row["tool_allowlist"] is None
        assert row["mcp_enabled"] is True
        assert row["memory_enabled"] is True
        assert row["applies_to_kinds"] == ["coordinator"]
        # A second coordinator persona, never the kind default.
        assert row["is_default"] is False
        assert row["enabled"] is True

    def test_refused_for_interactive(self, tmp_path: Path) -> None:
        db_path = tmp_path / "voice-kind.db"
        command.upgrade(_alembic_cfg(db_path), "dt_voice_persona")

        row, err = _resolve(db_path, "voice", "interactive")
        assert row is None
        assert "does not apply to kind 'interactive'" in err
        # The self-correction list offers only interactive personas.
        available = err.split("Available for interactive:", 1)[1]
        assert "voice" not in available

    def test_snapshot_freezes_the_voice_prompt(self, tmp_path: Path) -> None:
        db_path = tmp_path / "voice-snapshot.db"
        command.upgrade(_alembic_cfg(db_path), "dt_voice_persona")

        row, err = _resolve(db_path, "voice", "coordinator")
        assert err == "" and row is not None
        snap = snapshot_from_persona(row)
        assert snap.name == "voice"
        assert snap.prompt == load_persona_prompt("voice.md")
        assert snap.tools is None
        assert snap.mcp is True
        assert snap.memory is True


class TestVoicePromptFile:
    def test_is_prose_without_markdown_tables(self) -> None:
        assert _VOICE_PROMPT.is_file()
        text = _VOICE_PROMPT.read_text(encoding="utf-8")
        assert text.strip()
        # Everything the persona writes is spoken; the base prompt models that
        # by staying plain prose.  A table (or any table syntax) has no place.
        assert "|" not in text
        for line in text.splitlines():
            stripped = line.lstrip()
            assert not stripped.startswith(("#", "- ", "* ")), f"markdown line: {line!r}"

    def test_carries_the_voice_rules(self) -> None:
        text = _VOICE_PROMPT.read_text(encoding="utf-8")
        for rule in (
            "Everything you write is spoken aloud",
            "One to three short sentences",
            "no lists, tables, headings",
            "Acknowledge what the user said first",
            "only when the user explicitly asks for work",
            '"I was wondering" are conversation, not a request',
            "one agent per turn by default",
            "When the user asks for several agents at once, start them together",
            "server enforces the limit",
            "refused spawn",
            "Leave the model empty",
            "under 800 characters",
            "do not read its report unprompted",
            "Never cancel an agent just because a wait timed out",
            "Never claim that work is done",
        ):
            assert rule in text, f"voice prompt is missing: {rule!r}"
        # The cap is the operator's setting (coordinator.voice_max_agents_per_turn),
        # so the prompt must not tell the model a fixed number it would then
        # obey over a raised cap.
        assert "at most one agent" not in text

    def test_a_named_number_of_agents_is_started_together(self) -> None:
        """A turn in which the user names a count may start that many agents
        (coordinator.voice_max_requested_agents), but only when the spawn call
        sets ``user_requested_count``.  A prompt that only says "one per turn"
        makes the model split "four agents" over four turns."""
        text = _VOICE_PROMPT.read_text(encoding="utf-8")
        assert "user_requested_count" in text
        assert "names how many agents" in text
        # The one-step-at-a-time rule gives way to an explicit request.
        assert "did not ask for several agents at once" in text

    def test_a_request_for_several_agents_is_not_held_to_one(self) -> None:
        """Raising coordinator.voice_max_agents_per_turn is for a user who asks
        for several agents at once.  A prompt that only ever starts one would
        leave the raised cap unused, so the one-agent default and the
        one-step-at-a-time plan both yield to that request."""
        text = _VOICE_PROMPT.read_text(encoding="utf-8")
        assert "When the user asks for several agents at once, start them together" in text
        assert "and the user did not ask for several agents at once" in text
        assert "If a request needs several pieces of work, say so briefly" not in text

    def test_a_refused_spawn_is_not_repeated(self) -> None:
        """At the default limit of one, a batch for a user who asked for
        several agents is refused whole.  "Stop and ask the user" then led
        nowhere: the user says yes, the model sends the same batch and gets
        the same refusal.  So the prompt says a refused batch started nothing,
        that the same call is never sent again, and what to do instead."""
        text = _VOICE_PROMPT.read_text(encoding="utf-8")
        assert "a batch over the limit starts nothing" in text
        assert "never repeat the same call" in text
        assert "start no more than the refusal allows" in text
        assert "tell the user what was started and what was not" in text
        assert "a refused spawn means stop and ask the user" not in text

    def test_saying_an_agent_started_does_not_start_one(self) -> None:
        """Seen live: asked for a web search, the voice model answered "I've got
        an agent running the webread search now" and ended its turn without a
        tool call.  Nothing ran, and someone who only hears the reply cannot
        tell.  So the prompt ties every such claim to a spawn call, and says to
        make the call in the turn that announces it.  A follow-up to a finished
        agent is the same promise through another tool."""
        text = _VOICE_PROMPT.read_text(encoding="utf-8")
        assert "Never say an agent has started or is running unless a spawn call started it" in text
        assert "Saying so starts nothing" in text
        assert (
            "when you tell the user you are starting an agent or sending one a follow-up,"
            " make the call in that same turn" in text
        )


class TestVoicePersonaMigration:
    def test_upgrade_skips_an_existing_voice_row(self, tmp_path: Path) -> None:
        # Idempotency: an operator row that already owns the slug is the seed's
        # collision case.  The migration must leave it untouched, and its
        # downgrade must not delete it (it is not the built-in).
        db_path = tmp_path / "voice-existing.db"
        cfg = _alembic_cfg(db_path)
        command.upgrade(cfg, "083")

        engine = sa.create_engine(f"sqlite:///{db_path}")
        try:
            with engine.begin() as conn:
                conn.execute(
                    sa.text(
                        "INSERT INTO personas (persona_id, name, display_name, description, "
                        "base_prompt, base_prompt_file, tool_allowlist, mcp_enabled, "
                        "memory_enabled, applies_to_kinds, is_default, enabled, org_id, "
                        "created_by, created, updated) "
                        "VALUES ('op-voice', 'voice', 'My Voice', 'operator', 'Mine.', NULL, "
                        "NULL, 0, 1, '[\"coordinator\"]', 0, 1, '', 'u1', "
                        "'2026-01-01T00:00:00', '2026-01-01T00:00:00')"
                    )
                )
        finally:
            engine.dispose()

        command.upgrade(cfg, "dt_voice_persona")
        engine = sa.create_engine(f"sqlite:///{db_path}")
        try:
            with engine.connect() as conn:
                rows = conn.execute(
                    sa.text(
                        "SELECT persona_id, base_prompt, display_name FROM personas "
                        "WHERE name = 'voice'"
                    )
                ).fetchall()
        finally:
            engine.dispose()
        assert rows == [("op-voice", "Mine.", "My Voice")]

        command.downgrade(cfg, "083")
        assert "voice" in _persona_names(db_path)

    def test_downgrade_removes_the_unmodified_seed(self, tmp_path: Path) -> None:
        db_path = tmp_path / "voice-downgrade.db"
        cfg = _alembic_cfg(db_path)
        command.upgrade(cfg, "dt_voice_persona")
        assert "voice" in _persona_names(db_path)

        command.downgrade(cfg, "083")
        names = _persona_names(db_path)
        assert "voice" not in names
        # Other built-ins are untouched by 084's downgrade.
        assert {"engineer", "orchestrator", "scribe"} <= names

    def test_downgrade_keeps_an_edited_seed_row(self, tmp_path: Path) -> None:
        # An operator may customise a built-in row (the row keeps its file
        # source but gains inline prose, or edits the label).  Downgrade must
        # not throw that work away.
        db_path = tmp_path / "voice-edited.db"
        cfg = _alembic_cfg(db_path)
        command.upgrade(cfg, "dt_voice_persona")

        engine = sa.create_engine(f"sqlite:///{db_path}")
        try:
            with engine.begin() as conn:
                conn.execute(
                    sa.text("UPDATE personas SET base_prompt = 'Mine now.' WHERE name = 'voice'")
                )
        finally:
            engine.dispose()

        command.downgrade(cfg, "083")
        assert "voice" in _persona_names(db_path)
