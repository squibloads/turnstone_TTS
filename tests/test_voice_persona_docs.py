"""Documentation and admin-view completeness for the voice persona.

A voice session is a coordinator created with the ``voice`` persona.  The
settings registry points the voice-persona settings at
``docs/voice.md#voice-persona``, so that heading is a public anchor: renaming
it turns every "learn more" link in Admin › Settings into a dead link.  The
admin Memories scope filter is a fixed list in the console HTML, so it must
not keep offering the retired ``voice`` scope; the console admin API itself
accepts any scope string and needs no matching list.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from tests.test_voice_docs import heading_slugs

_ROOT = Path(__file__).resolve().parents[1]
_VOICE_DOC = _ROOT / "docs" / "voice.md"
_MEMORY_DOC = _ROOT / "docs" / "memory.md"
_CONSOLE_INDEX = _ROOT / "turnstone" / "console" / "static" / "index.html"
_MEMORY_TOOL = _ROOT / "turnstone" / "tools" / "memory.json"


def _voice_text() -> str:
    assert _VOICE_DOC.is_file(), f"missing {_VOICE_DOC}"
    return _VOICE_DOC.read_text(encoding="utf-8")


def _voice_memories_section() -> str:
    """The Voice memories subsection, on one line so a wrapped phrase matches."""
    text = _voice_text()
    start = text.index("\n### Voice memories\n")
    end = text.index("\n## ", start)
    nxt = text.find("\n### ", start + 1)
    if nxt != -1:
        end = min(end, nxt)
    return " ".join(text[start:end].split())


def test_voice_doc_publishes_the_persona_anchor() -> None:
    """The registry's reference_urls end at ``#voice-persona``."""
    assert "voice-persona" in heading_slugs(_voice_text())


def test_voice_doc_documents_the_persona_subsections() -> None:
    slugs = heading_slugs(_voice_text())
    assert "voice-memories" in slugs
    assert "starting-agents" in slugs
    assert "voice-model-role" in slugs
    assert "voice-reasoning-effort" in slugs


def test_voice_doc_names_the_persona_settings() -> None:
    text = _voice_text()
    for key in (
        "coordinator.voice_model_alias",
        "coordinator.voice_reasoning_effort",
        "coordinator.voice_max_agents_per_turn",
        "coordinator.voice_max_requested_agents",
        "coordinator.voice_child_model",
    ):
        assert key in text, f"docs/voice.md must name {key}"


def test_voice_coordinator_settings_link_to_real_headings() -> None:
    """Every coordinator.voice_* "learn more" link must land on a heading in
    docs/voice.md — the audio.* sweep in test_voice_docs.py does not cover the
    coordinator-scoped voice roles."""
    from turnstone.core.settings_registry import SETTINGS
    from turnstone.core.voice_config import VOICE_DOCS_URL

    slugs = heading_slugs(_voice_text())
    prefix = VOICE_DOCS_URL + "#"
    keys = [key for key in SETTINGS if key.startswith("coordinator.voice_")]
    assert keys, "positive control: the registry has coordinator.voice_* settings"
    problems: list[str] = []
    for key in keys:
        defn = SETTINGS[key]
        if not defn.help.strip():
            problems.append(f"{key}: empty help")
        if not defn.reference_url.startswith(prefix):
            problems.append(f"{key}: reference_url {defn.reference_url!r} lacks {prefix!r}")
            continue
        anchor = defn.reference_url[len(prefix) :]
        if anchor not in slugs:
            problems.append(f"{key}: anchor #{anchor} is not a heading in docs/voice.md")
    assert not problems, "\n".join(problems)


def test_memory_doc_says_voice_sessions_use_the_interactive_scopes() -> None:
    text = _MEMORY_DOC.read_text(encoding="utf-8")
    # Positive control: the scope table still exists and lists a shared scope.
    assert re.search(r"^\|\s*`global`\s*\|", text, re.MULTILINE), (
        "positive control: docs/memory.md's scope table exists"
    )
    assert not re.search(r"^\|\s*`voice`\s*\|", text, re.MULTILINE), (
        "docs/memory.md must not list the retired voice scope"
    )
    assert "same scopes as an interactive session" in text, (
        "docs/memory.md must say a voice coordinator uses the interactive scopes"
    )
    assert re.search(r"\]\(voice\.md#voice-persona\)", text), (
        "docs/memory.md must point at the voice persona section"
    )


def test_admin_memories_scope_filter_omits_the_retired_voice_scope() -> None:
    """The Memories tab's scope select is a fixed list in index.html."""
    html = _CONSOLE_INDEX.read_text(encoding="utf-8")
    select = re.search(
        r'<select[^>]*id="mem-filter-scope".*?</select>',
        html,
        re.DOTALL,
    )
    assert select, "positive control: the admin Memories scope filter exists"
    assert re.search(r'<option value="global">global</option>', select.group(0)), (
        "positive control: the admin Memories scope filter lists a live scope"
    )
    assert not re.search(r'<option value="voice">', select.group(0)), (
        "the admin Memories scope filter must not offer the retired voice scope"
    )


def test_a_text_orchestrator_reads_a_voice_memory_only_through_a_project() -> None:
    """A text coordinator sees its ``coordinator`` scope and an attached
    project, never ``global``.  A voice save with no project lands in
    ``global``, so neither the model-facing description nor the docs may say an
    orchestrator simply reads what a voice session saved."""
    tool = json.loads(_MEMORY_TOOL.read_text(encoding="utf-8"))
    description = " ".join(tool["kind_variants"]["voice"]["description"].split())
    for label, text in (
        ("the memory tool's voice description", description),
        ("docs/voice.md, Voice memories", _voice_memories_section()),
    ):
        assert "orchestrator" in text, f"positive control: {label} names the orchestrator"
        assert "orchestrator or interactive session" not in text, label
        assert re.search(r"orchestrator[^.]*\bonly through a project\b", text), label


def test_voice_doc_says_who_reads_a_global_row_and_what_the_migration_published() -> None:
    """An unattached voice save lands in ``global``, which every user reads.
    The retired ``voice`` scope was private to its user, so the docs have to
    say the migration published those rows and kept one row per name."""
    section = _voice_memories_section()
    assert "retired `voice` scope" in section, "positive control: the migration is mentioned"
    assert "visible to every user" in section
    assert "private to the user who saved them" in section
    assert "only the newest" in section
