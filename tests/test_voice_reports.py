"""Tests for voice-session agent reports (the report queue slice).

A voice session is a coordinator created with the ``voice`` persona.  It must
never block its turn inside ``wait_for_workstream`` — the user has stopped
listening by the time a child finishes — so a finished child leaves a report
row, offered on the next genuine user turn.  These tests cover the three
halves that must agree: the tool lists each coordinator kind sees, the
capture path in ``CoordinatorAdapter`` (one row per finished turn), and the
session half (offer note, ``voice_report`` read/dismiss, persistence across a
fresh session object).
"""

from __future__ import annotations

import json
import re
from typing import Any
from unittest.mock import MagicMock

import pytest

from tests._session_helpers import make_registered_session, make_session, prepare_call
from turnstone.console.coordinator_adapter import CoordinatorAdapter
from turnstone.core.personas import PersonaSnapshot
from turnstone.core.storage._registry import init_storage, is_storage_initialized, reset_storage
from turnstone.core.storage._utils import VOICE_REPORT_BODY_MAX_BYTES
from turnstone.core.tools import BUILTIN_TOOL_NAMES, COORDINATOR_TOOLS, VOICE_COORDINATOR_TOOLS
from turnstone.core.voice_config import VOICE_REPORT_STATES
from turnstone.core.workstream import Workstream, WorkstreamKind

_COORD = "a" * 32
_CHILD = "b" * 32


@pytest.fixture
def storage(tmp_path: Any) -> Any:
    """Process-global backend on its own SQLite file, closed after the test."""
    reset_storage()
    backend = init_storage("sqlite", path=str(tmp_path / "voice-reports.db"), run_migrations=False)
    try:
        yield backend
    finally:
        reset_storage()


# ---------------------------------------------------------------------------
# Tool lists
# ---------------------------------------------------------------------------


def _names(tools: list[dict[str, Any]]) -> set[str]:
    return {t["function"]["name"] for t in tools}


def test_voice_gets_the_report_tool_and_not_the_blocking_wait() -> None:
    names = _names(VOICE_COORDINATOR_TOOLS)
    assert "voice_report" in names
    assert "wait_for_workstream" not in names


def test_plain_coordinator_keeps_the_wait_and_not_the_report_tool() -> None:
    names = _names(COORDINATOR_TOOLS)
    assert "wait_for_workstream" in names
    assert "voice_report" not in names


def test_voice_report_is_absent_from_every_other_surface() -> None:
    # The voice tool must not leak into the interactive union either: it
    # reads a voice user's private reports, and a text session has none.
    from turnstone.core.tools import INTERACTIVE_TOOLS, TASK_AGENT_TOOLS, TOOLS

    assert "voice_report" in _names(TOOLS)  # the loader still owns the file
    for lane in (INTERACTIVE_TOOLS, TASK_AGENT_TOOLS):
        assert "voice_report" not in _names(lane)


def test_a_voice_session_is_built_with_the_swap(storage: Any) -> None:
    """The constants are only half the contract: the session must build its
    lane from them, and a plain coordinator must build the other one."""
    voice = _voice_session()
    assert "voice_report" in _names(voice._tools)
    assert "wait_for_workstream" not in _names(voice._tools)
    # #1442: the shelf fix must survive the session-build path, not just the
    # module constant.
    assert "open_preview" in _names(voice._tools)

    plain = _plainer_session()
    assert "wait_for_workstream" in _names(plain._tools)
    assert "voice_report" not in _names(plain._tools)
    # #1442: the preview pane is the voice surface's, not the text
    # coordinator's — voice sits between coordinator and interactive.
    assert "open_preview" not in _names(plain._tools)


def test_a_voice_session_prepares_a_local_preview(storage: Any) -> None:
    """A voice turn can dispatch the tool without approval or a spinner."""
    session = _voice_session()
    item = prepare_call(
        session,
        {
            "id": "c1",
            "type": "function",
            "function": {
                "name": "open_preview",
                "arguments": '{"target": "chart.png"}',
            },
        },
    )
    assert "error" not in item
    assert item["target_kind"] == "path"
    assert item["needs_approval"] is False


def test_voice_tool_text_names_only_tools_voice_has() -> None:
    """The spawn tools tell a text coordinator to wait on its children.

    Voice has no wait, and dispatch refuses a tool the request did not send, so
    the same sentence would steer a spoken turn into a refused call.
    """
    tools = _voice_session()._get_active_tools()
    # A name that is also a plain word (search, watch) may be meant as the word.
    lacking = {n for n in BUILTIN_TOOL_NAMES - _names(tools) if "_" in n or n == "bash"}
    assert "wait_for_workstream" in lacking
    named = {
        (tool["function"]["name"], name)
        for tool in tools
        for name in lacking
        if re.search(rf"\b{name}\b", json.dumps(tool["function"]))
    }
    assert not named

    plain = {t["function"]["name"]: t["function"] for t in _plainer_session()._get_active_tools()}
    for spawn in ("spawn_workstream", "spawn_batch"):
        assert "wait_for_workstream(ws_ids=" in plain[spawn]["description"]


def test_voice_surface_is_the_coordinator_surface_plus_the_swap() -> None:
    # Nothing else may drift: the two lists differ by exactly the voice-only
    # tools one way and the voice-excluded wait the other, so a later tool
    # change cannot silently fall out of voice.
    voice, plain = _names(VOICE_COORDINATOR_TOOLS), _names(COORDINATOR_TOOLS)
    assert voice - plain == {"voice_report", "open_preview"}
    assert plain - voice == {"wait_for_workstream"}


def test_open_preview_is_voice_and_interactive_but_not_text_coordinator() -> None:
    # #1442: the preview pane was a shelf gap, not a transport gap.  Voice is
    # its own environment between coordinator and interactive, so this is one
    # tool landing on voice AND interactive — not a dual-kind coordinator
    # widening.
    from turnstone.core.tools import INTERACTIVE_TOOLS

    assert "open_preview" in _names(VOICE_COORDINATOR_TOOLS)
    assert "open_preview" in _names(INTERACTIVE_TOOLS)
    assert "open_preview" not in _names(COORDINATOR_TOOLS)


def test_voice_open_preview_steers_away_from_url_targets() -> None:
    # The voice persona does not browse the web, and a URL preview is
    # approval-gated network egress.  The ``voice`` kind variant keeps the
    # tool available while steering a spoken session to local/attachment
    # targets.  Pinned loosely (phrases, not full prose) so wording edits
    # do not turn this into a change detector.
    from turnstone.core.tools import INTERACTIVE_TOOLS

    voice = next(t for t in VOICE_COORDINATOR_TOOLS if t["function"]["name"] == "open_preview")
    interactive = next(t for t in INTERACTIVE_TOOLS if t["function"]["name"] == "open_preview")
    voice_desc = voice["function"]["description"].lower()
    assert "do not open http(s) urls" in voice_desc
    assert "attachment:" in voice_desc
    assert voice["function"]["description"] != interactive["function"]["description"]
    target_desc = voice["function"]["parameters"]["properties"]["target"]["description"]
    assert "do not pass an http(s) url" in target_desc.lower()


def test_voice_open_preview_does_not_send_the_model_after_a_childs_file() -> None:
    """The preview runs in the voice session's own process.  An attachment
    must belong to this conversation, and a path is read from this session's
    host, which need not be the host the agent wrote on.  The wording must not
    tell the model to start an agent and preview what it produces: that spends
    an agent and, unless the two share a filesystem, ends in "file not
    found"."""
    voice = next(t for t in VOICE_COORDINATOR_TOOLS if t["function"]["name"] == "open_preview")
    desc = " ".join(voice["function"]["description"].lower().split())
    target = " ".join(
        voice["function"]["parameters"]["properties"]["target"]["description"].lower().split()
    )
    for label, text in (("description", desc), ("target", target)):
        assert "attachment:<id>" in text, f"positive control: {label} names the attachment form"
        assert "child" not in text, label
        assert "to fetch" not in text, label
    assert "cannot be opened from here" in desc
    assert "preview the file" not in desc
    # Only the attachment is certain.  A path can work where the console and
    # the node share a filesystem, so the text says the host may differ rather
    # than that the file is always out of reach.
    assert "may not share" in desc


def test_voice_open_preview_states_the_web_rule_as_a_rule() -> None:
    """A URL target is not blocked for a voice session: it goes through the
    same approval gate as anywhere else.  Leaving web pages alone is the voice
    persona's rule, so the model must not tell the user the session is unable
    to show one."""
    voice = next(t for t in VOICE_COORDINATOR_TOOLS if t["function"]["name"] == "open_preview")
    desc = " ".join(voice["function"]["description"].lower().split())
    assert "do not open http(s) urls" in desc, "positive control: the rule is still stated"
    assert "voice sessions do not open web pages" in desc
    assert "cannot show" not in desc


# ---------------------------------------------------------------------------
# Capture — the adapter side
# ---------------------------------------------------------------------------


def _adapter(storage: Any) -> CoordinatorAdapter:
    return CoordinatorAdapter(
        collector=MagicMock(),
        ui_factory=lambda ws: MagicMock(),
        session_factory=lambda *a, **kw: MagicMock(),
    )


class _UIRecorder:
    def __init__(self) -> None:
        self.enqueued: list[dict[str, Any]] = []

    def _enqueue(self, payload: dict[str, Any]) -> None:
        self.enqueued.append(payload)


def _wire(adapter: CoordinatorAdapter, persona: str) -> _UIRecorder:
    """Install a coordinator under ``persona`` and register ``_CHILD`` under it."""
    coord_ws = Workstream(id=_COORD, name="ws-coord")
    coord_ws.kind = WorkstreamKind.COORDINATOR
    coord_ws.user_id = "u1"
    coord_ws.persona = persona
    recorder = _UIRecorder()
    coord_ws.ui = recorder  # type: ignore[assignment]
    adapter._registry.install(_COORD, recorder)
    adapter._registry.merge_children(_COORD, [_CHILD])

    manager = MagicMock()
    manager.get.side_effect = lambda ws_id: coord_ws if ws_id == _COORD else None
    adapter.attach(manager)
    return recorder


def _seed_child(storage: Any, message: str = "The research is done.") -> None:
    storage.register_workstream(
        _CHILD,
        node_id="node-1",
        name="ws-child",
        user_id="u1",
        kind=WorkstreamKind.INTERACTIVE,
    )
    storage.update_workstream_title(_CHILD, "Research the market")
    storage.save_message(_CHILD, "assistant", message)


def _state(adapter: CoordinatorAdapter, state: str) -> None:
    adapter._dispatch_child_event(
        {"type": "cluster_state", "ws_id": _CHILD, "state": state, "node_id": "node-1"}
    )


class TestCapture:
    def test_a_finished_child_leaves_one_pending_report(self, storage: Any) -> None:
        _seed_child(storage)
        adapter = _adapter(storage)
        _wire(adapter, persona="voice")

        _state(adapter, "running")
        _state(adapter, "idle")

        reports = storage.list_voice_reports(_COORD, None)
        assert len(reports) == 1
        assert reports[0]["state"] == "pending"
        assert reports[0]["child_ws_id"] == _CHILD
        assert reports[0]["title"] == "Research the market"
        assert reports[0]["body"] == "The research is done."

    def test_an_unchanged_state_event_is_not_a_second_report(self, storage: Any) -> None:
        # The collector re-emits unchanged states on every token tick; only a
        # transition INTO a finished state is news.
        _seed_child(storage)
        adapter = _adapter(storage)
        _wire(adapter, persona="voice")

        _state(adapter, "idle")
        _state(adapter, "idle")
        _state(adapter, "idle")
        assert len(storage.list_voice_reports(_COORD, None)) == 1

    def test_a_second_turn_after_work_is_a_second_report(self, storage: Any) -> None:
        _seed_child(storage)
        adapter = _adapter(storage)
        _wire(adapter, persona="voice")

        _state(adapter, "idle")
        _state(adapter, "running")
        storage.save_message(_CHILD, "assistant", "Second answer.")
        _state(adapter, "idle")

        reports = storage.list_voice_reports(_COORD, None)
        assert [r["body"] for r in reports] == ["The research is done.", "Second answer."]

    def test_an_error_captures_the_persisted_cause(self, storage: Any) -> None:
        _seed_child(storage, message="partial output")
        storage.save_workstream_config(_CHILD, {"last_error": "provider 500 after retries"})
        adapter = _adapter(storage)
        _wire(adapter, persona="voice")

        _state(adapter, "error")

        reports = storage.list_voice_reports(_COORD, None)
        assert len(reports) == 1
        assert "provider 500" in reports[0]["body"]

    def test_a_long_last_message_is_cut_to_the_storage_bound(self, storage: Any) -> None:
        # The wait helper hands back the whole message; the report row has a
        # byte bound the storage edge enforces by raising.  Capture must cut
        # to it, or a long answer leaves no report at all.
        message = "x" * (VOICE_REPORT_BODY_MAX_BYTES + 500)
        _seed_child(storage, message=message)
        adapter = _adapter(storage)
        _wire(adapter, persona="voice")

        _state(adapter, "idle")

        reports = storage.list_voice_reports(_COORD, None)
        assert len(reports) == 1
        assert reports[0]["body"] == "x" * VOICE_REPORT_BODY_MAX_BYTES

    def test_the_cut_never_splits_a_character(self, storage: Any) -> None:
        # One ASCII byte shifts every two-byte character off the bound, so a
        # plain byte slice would end in half of one.
        message = "a" + "é" * VOICE_REPORT_BODY_MAX_BYTES
        _seed_child(storage, message=message)
        adapter = _adapter(storage)
        _wire(adapter, persona="voice")

        _state(adapter, "idle")

        reports = storage.list_voice_reports(_COORD, None)
        assert len(reports) == 1
        body = reports[0]["body"]
        assert body == "a" + "é" * ((VOICE_REPORT_BODY_MAX_BYTES - 1) // 2)
        assert len(body.encode("utf-8")) <= VOICE_REPORT_BODY_MAX_BYTES

    def test_a_long_error_cause_is_cut_to_the_storage_bound(self, storage: Any) -> None:
        _seed_child(storage, message="partial output")
        cause = "provider 500 " + "y" * (VOICE_REPORT_BODY_MAX_BYTES * 2)
        storage.save_workstream_config(_CHILD, {"last_error": cause})
        adapter = _adapter(storage)
        _wire(adapter, persona="voice")

        _state(adapter, "error")

        reports = storage.list_voice_reports(_COORD, None)
        assert len(reports) == 1
        assert reports[0]["body"].startswith("provider 500 ")
        assert len(reports[0]["body"].encode("utf-8")) <= VOICE_REPORT_BODY_MAX_BYTES

    def test_text_coordinators_capture_nothing(self, storage: Any) -> None:
        _seed_child(storage)
        adapter = _adapter(storage)
        _wire(adapter, persona="orchestrator")

        _state(adapter, "running")
        _state(adapter, "idle")
        assert storage.list_voice_reports(_COORD, None) == []

    def test_a_working_child_captures_nothing(self, storage: Any) -> None:
        _seed_child(storage)
        adapter = _adapter(storage)
        _wire(adapter, persona="voice")

        for state in ("thinking", "running", "attention", "evaluation"):
            _state(adapter, state)
        assert storage.list_voice_reports(_COORD, None) == []

    def test_capture_never_breaks_the_dashboard_fanout(self, storage: Any) -> None:
        # A report failure must not cost the child_ws_state event: the state
        # dispatch thread is the only path a dashboard has.
        _seed_child(storage)
        adapter = _adapter(storage)
        recorder = _wire(adapter, persona="voice")
        storage.create_voice_report = MagicMock(side_effect=RuntimeError("boom"))  # type: ignore[method-assign]

        _state(adapter, "idle")
        assert [p["type"] for p in recorder.enqueued] == ["child_ws_state"]

    def test_closing_a_coordinator_forgets_its_capture_state(self, storage: Any) -> None:
        _seed_child(storage)
        adapter = _adapter(storage)
        _wire(adapter, persona="voice")
        adapter._last_child_states[(_COORD, _CHILD)] = "idle"

        adapter.emit_closed(_COORD)
        assert adapter._last_child_states == {}


# ---------------------------------------------------------------------------
# Offer, read, dismiss — the session side
# ---------------------------------------------------------------------------


def _voice_session(
    *, ws_id: str = _COORD, registered: bool = False, tools: frozenset[str] | None = None
) -> Any:
    """*registered* gives the session a durable workstream row, which a test
    needs before it can read back what the session stored.  *tools* is the
    persona's fixed tool list; the seeded voice persona has none."""
    kwargs: dict[str, Any] = dict(
        ws_id=ws_id,
        user_id="u1",
        kind=WorkstreamKind.COORDINATOR,
        persona_snapshot=PersonaSnapshot(
            name="voice", prompt="", tools=tools, mcp=True, memory=True
        ),
    )
    session = (make_registered_session if registered else make_session)(**kwargs)
    return session


def _plainer_session() -> Any:
    return make_session(
        ws_id=_COORD,
        user_id="u1",
        kind=WorkstreamKind.COORDINATOR,
    )


def _report(storage: Any, body: str = "All done.", title: str = "Research") -> dict[str, Any]:
    return storage.create_voice_report(_COORD, _CHILD, title=title, body=body)


def _user_turn(session: Any, text: str = "what's new?") -> None:
    """Admit one user turn the way a send does: storage reads while planning,
    the in-memory commit, then the deferred writes in order."""
    from turnstone.core.session import _GenuineUserTurnPlan

    plan = _GenuineUserTurnPlan(
        content=text,
        principal_id="u1",
        memory_pointer="",
        voice_reports=session._plan_voice_reports(),
    )
    deferred: list[Any] = []
    session._append_genuine_user_turn(plan, (), deferred_persistence=deferred)
    for write in deferred:
        write()


def _notes(session: Any) -> list[str]:
    return [turn.text for turn in session.messages if turn.source == "voice_reports"]


class TestOffer:
    def test_the_note_appears_once_and_marks_pending_offered(self, storage: Any) -> None:
        report = _report(storage)
        session = _voice_session()

        _user_turn(session)

        notes = _notes(session)
        assert len(notes) == 1
        assert "Research" in notes[0]
        assert report["report_id"] in notes[0]
        assert "Answer the user first" in notes[0]
        assert (
            storage.list_voice_reports(_COORD, ("offered",))[0]["report_id"]
            == (report["report_id"])
        )
        assert storage.list_voice_reports(_COORD, ("pending",)) == []

    def test_an_offered_report_is_still_listed_on_the_next_turn(self, storage: Any) -> None:
        # The user may not answer the offer in the same breath.  It keeps
        # being offered, and no second state change is attempted.
        _report(storage)
        session = _voice_session()
        _user_turn(session)
        _user_turn(session, "still there?")
        assert len(_notes(session)) == 2
        assert storage.list_voice_reports(_COORD, ("offered",))[0]["state"] == "offered"

    def test_no_reports_means_no_note(self, storage: Any) -> None:
        session = _voice_session()
        _user_turn(session)
        assert _notes(session) == []

    def test_a_text_coordinator_gets_no_note(self, storage: Any) -> None:
        _report(storage)
        session = _plainer_session()
        _user_turn(session)
        assert _notes(session) == []
        # Untouched: the report stays pending for the voice session.
        assert len(storage.list_voice_reports(_COORD, ("pending",))) == 1

    def test_the_offer_never_initializes_storage(self, tmp_path: Any, monkeypatch: Any) -> None:
        # ``get_storage`` auto-initializes SQLite, which would drop a stray
        # database in the process's cwd from a pure read path.  Construct
        # first, reset, then chdir somewhere new: the offer must stay a no-op.
        session = _voice_session()
        reset_storage()
        elsewhere = tmp_path / "after-reset"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        before = len(session.messages)

        reports = session._plan_voice_reports()
        deferred: list[Any] = []
        session._append_voice_report_note(reports, deferred)

        assert reports == ()
        assert deferred == []
        assert len(session.messages) == before
        assert is_storage_initialized() is False
        assert not (elsewhere / ".turnstone.db").exists()

    def test_planning_reads_the_reports_and_the_commit_touches_no_storage(
        self, storage: Any, monkeypatch: Any
    ) -> None:
        """The commit that admits a user turn runs under the generation lock,
        which may guard only in-memory work: a slow read or write there holds
        up Stop and close.  The read belongs to planning and the mark to the
        deferred writes, which run after the lock is released."""
        from turnstone.core.session import _GenuineUserTurnPlan

        report = _report(storage)
        session = _voice_session(registered=True)
        calls: list[str] = []
        real_list = storage.list_voice_reports
        real_update = storage.update_voice_report_state

        def _list(*args: Any, **kwargs: Any) -> Any:
            calls.append("list")
            return real_list(*args, **kwargs)

        def _update(*args: Any, **kwargs: Any) -> Any:
            calls.append("update")
            return real_update(*args, **kwargs)

        monkeypatch.setattr(storage, "list_voice_reports", _list)
        monkeypatch.setattr(storage, "update_voice_report_state", _update)

        plan = session._plan_genuine_user_turn("what's new?", "u1")
        assert [row["report_id"] for row in plan.voice_reports] == [report["report_id"]]
        assert calls == ["list"]

        calls.clear()
        deferred: list[Any] = []
        session._append_genuine_user_turn(plan, (), deferred_persistence=deferred)
        assert len(_notes(session)) == 1
        assert calls == [], "the commit reached storage"

        # The mark is the last deferred write, so it lands after the note's own
        # row: a crash between the two offers the report again next turn.
        for write in deferred[:-1]:
            write()
        assert calls == []
        # ... and the note's row really is stored by then, not just queued.
        stored = [row.get("_source") for row in storage.load_messages(_COORD)]
        assert "voice_reports" in stored, stored
        deferred[-1]()
        assert calls == ["update"]
        assert real_list(_COORD, ("offered",))[0]["report_id"] == report["report_id"]
        assert isinstance(plan, _GenuineUserTurnPlan)

    def test_an_empty_queued_flush_reads_no_reports(self, storage: Any, monkeypatch: Any) -> None:
        """A queued flush is planned after every tool round and on every Stop,
        nearly always with nothing to send.  An empty plan is never admitted,
        so it must not cost a storage read; one with text reads as a send does."""
        report = _report(storage)
        session = _voice_session()
        reads: list[int] = []
        real_list = storage.list_voice_reports

        def _list(*args: Any, **kwargs: Any) -> Any:
            reads.append(1)
            return real_list(*args, **kwargs)

        monkeypatch.setattr(storage, "list_voice_reports", _list)

        empty = session._prepare_queued_flush("", include_queue=False)
        assert empty.turn.content == "" and empty.turn.voice_reports == ()
        assert reads == []

        plan = session._prepare_queued_flush("go on", include_queue=False)
        assert [row["report_id"] for row in plan.turn.voice_reports] == [report["report_id"]]
        assert len(reads) == 1

    def test_a_failed_mark_does_not_fail_the_turn(self, storage: Any, monkeypatch: Any) -> None:
        _report(storage)
        session = _voice_session()

        def _boom(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("storage is down")

        monkeypatch.setattr(storage, "update_voice_report_state", _boom)
        _user_turn(session)
        assert len(_notes(session)) == 1
        # Still pending, so the next turn offers it again.
        assert len(storage.list_voice_reports(_COORD, ("pending",))) == 1

    def test_the_note_lists_at_most_six_reports(self, storage: Any) -> None:
        for n in range(8):
            storage.create_voice_report(_COORD, f"{n:032x}", title=f"Agent {n}", body="done")
        session = _voice_session()
        _user_turn(session)
        note = _notes(session)[0]
        bullets = [line for line in note.splitlines() if line.startswith("  - ")]
        assert len(bullets) == 6
        assert "...and 2 more" in note
        # Only the listed ones were offered; the rest wait for the next turn.
        assert len(storage.list_voice_reports(_COORD, ("pending",))) == 2

    def test_the_note_is_a_system_turn_not_user_text(self, storage: Any) -> None:
        _report(storage)
        session = _voice_session()
        _user_turn(session, "hello")
        assert session.messages[-2].role.value == "user"  # the human turn
        assert session.messages[-2].text == "hello"
        assert session.messages[-1].role.value == "system"
        assert session.messages[-1].source == "voice_reports"


def test_voice_wait_call_is_refused_before_it_blocks(storage: Any) -> None:
    """The tool is not offered, but a replayed transcript can still call it.

    A voice turn that parks in ``wait_for_workstream`` is the exact failure
    this slice exists to remove.  A voice request never offers the tool, so
    dispatch refuses the call before a preparer sees it - the client is never
    asked to block.  The refusal says what to do instead: told only that the
    tool is not available, the model may poll the agent while the user waits.
    The user did nothing wrong, so their page gets no separate error line.
    """
    session = _voice_session()
    session._coord_client = MagicMock()
    session.ui = MagicMock()
    item = prepare_call(
        session,
        {
            "id": "call-w",
            "type": "function",
            "function": {
                "name": "wait_for_workstream",
                "arguments": json.dumps({"ws_ids": [_CHILD]}),
            },
        },
    )
    assert "not available in a voice session" in item["error"]
    assert "answer the user now" in item["error"]
    assert "execute" not in item
    session._coord_client.wait_for_workstream.assert_not_called()
    session.ui.on_error.assert_not_called()


def test_other_calls_voice_did_not_offer_keep_the_general_refusal(storage: Any) -> None:
    """Only the wait has a voice answer; every other stray call reads and reports as usual."""
    session = _voice_session()
    session.ui = MagicMock()
    item = prepare_call(
        session,
        {"id": "call-b", "type": "function", "function": {"name": "bash", "arguments": "{}"}},
    )
    assert "is not available now" in item["error"]
    assert "voice session" not in item["error"]
    session.ui.on_error.assert_called_once()


def test_a_text_coordinator_can_still_prepare_the_wait(storage: Any) -> None:
    session = _plainer_session()
    session._coord_client = MagicMock()
    item = prepare_call(
        session,
        {
            "id": "call-w",
            "type": "function",
            "function": {
                "name": "wait_for_workstream",
                "arguments": json.dumps({"ws_ids": [_CHILD]}),
            },
        },
    )
    assert "error" not in item
    assert item["func_name"] == "wait_for_workstream"


class TestVoiceReportTool:
    def _prepared(self, session: Any, action: str, report_id: str) -> dict[str, Any]:
        item = prepare_call(
            session,
            {
                "id": "call-1",
                "type": "function",
                "function": {
                    "name": "voice_report",
                    "arguments": json.dumps({"action": action, "report_id": report_id}),
                },
            },
        )
        return item

    def test_read_returns_the_body_and_marks_it_read(self, storage: Any) -> None:
        report = _report(storage, body="The market grew 12%.")
        session = _voice_session()

        item = self._prepared(session, "read", report["report_id"])
        assert item.get("needs_approval") is False
        _call_id, output = item["execute"](item)

        payload = json.loads(output)
        assert payload["body"] == "The market grew 12%."
        assert payload["title"] == "Research"
        assert payload["state"] == "read"
        assert (
            storage.list_voice_reports(_COORD, ("read",))[0]["report_id"] == (report["report_id"])
        )

    def test_dismiss_marks_it_dismissed_without_the_body(self, storage: Any) -> None:
        report = _report(storage, body="secret body")
        session = _voice_session()

        item = self._prepared(session, "dismiss", report["report_id"])
        _call_id, output = item["execute"](item)

        payload = json.loads(output)
        assert payload == {"report_id": report["report_id"], "state": "dismissed"}
        assert "secret body" not in output
        assert (
            storage.list_voice_reports(_COORD, ("dismissed",))[0]["report_id"]
            == (report["report_id"])
        )

    def test_a_fixed_tool_list_keeps_the_report_tool(self, storage: Any) -> None:
        """The report note tells the model to call ``voice_report``.

        A persona can allow a fixed list of tools, and its editor does not
        offer this one as a choice.  Dispatch refuses a tool the request did
        not send, so a report could then be offered but never read or
        dismissed, and the note would come back on every turn.
        """
        report = _report(storage, body="The market grew 12%.")
        picked = frozenset({"spawn_workstream"})
        session = _voice_session(tools=picked)
        assert _names(session._get_active_tools()) == {"spawn_workstream", "voice_report"}

        _user_turn(session)
        assert "voice_report(" in _notes(session)[-1]
        item = self._prepared(session, "read", report["report_id"])
        _call_id, output = item["execute"](item)
        assert json.loads(output)["body"] == "The market grew 12%."

        # A persona set to no tools sends none, and starts no agents to report.
        assert _voice_session(tools=frozenset())._get_active_tools() == []

        # The list stays exact for everyone else.
        text = make_session(
            ws_id=_COORD,
            user_id="u1",
            kind=WorkstreamKind.COORDINATOR,
            persona_snapshot=PersonaSnapshot(
                name="executive", prompt="", tools=picked, mcp=True, memory=True
            ),
        )
        assert _names(text._get_active_tools()) == picked

    def test_an_unknown_report_is_refused(self, storage: Any) -> None:
        session = _voice_session()
        item = self._prepared(session, "read", "f" * 32)
        index, output = item["execute"](item)
        assert index == "call-1"
        assert output.startswith("Error: no report")

    def test_another_sessions_report_is_not_readable(self, storage: Any) -> None:
        # ``report_id`` is globally unique, so a guessed/foreign id must read
        # as missing rather than leak a different user's report.
        foreign = storage.create_voice_report("c" * 32, _CHILD, title="Theirs", body="theirs")
        session = _voice_session()
        item = self._prepared(session, "read", foreign["report_id"])
        _call_id, output = item["execute"](item)
        assert output.startswith("Error: no report")
        assert storage.list_voice_reports("c" * 32, ("pending",))[0]["state"] == "pending"

    def test_a_dismissed_report_cannot_be_read(self, storage: Any) -> None:
        report = _report(storage)
        storage.update_voice_report_state(report["report_id"], "dismissed")
        session = _voice_session()
        item = self._prepared(session, "read", report["report_id"])
        _call_id, output = item["execute"](item)
        assert "dismissed" in output

    def test_a_text_coordinator_is_refused(self, storage: Any) -> None:
        report = _report(storage)
        session = _plainer_session()
        # Dispatch refuses it, because a text coordinator's request never offers the tool.
        item = self._prepared(session, "read", report["report_id"])
        assert "is not available now" in item["error"]
        assert "execute" not in item
        # The preparer holds the same line by itself, so a report stays closed to a text
        # coordinator whatever its request offered.
        args = {"action": "read", "report_id": report["report_id"]}
        assert "voice session" in session._prepare_voice_report("call-1", args)["error"]

    def test_bad_arguments_are_refused_at_prepare(self, storage: Any) -> None:
        session = _voice_session()
        assert "action must be one of" in self._prepared(session, "shout", "a" * 32)["error"]
        assert "report_id is required" in self._prepared(session, "read", "")["error"]


class TestPersistence:
    def test_pending_reports_survive_a_fresh_session(self, storage: Any) -> None:
        # A console restart reopens the workstream as a new ChatSession on the
        # same storage; the queue is in the DB precisely so nothing is lost.
        _report(storage, body="Still waiting.")
        first = _voice_session()
        assert first.ws_id == _COORD

        second = _voice_session()
        _user_turn(second, "back again")

        note = _notes(second)[0]
        assert "Still waiting." not in note  # the note carries the title + id
        assert "Research" in note
        assert storage.list_voice_reports(_COORD, None)[0]["state"] == "offered"


def test_report_states_are_the_contract_vocabulary() -> None:
    assert VOICE_REPORT_STATES == ("pending", "offered", "read", "dismissed")


# ---------------------------------------------------------------------------
# Announce: a finished agent speaks up while the session is idle
# ---------------------------------------------------------------------------


class _Store:
    def __init__(self, values: dict[str, Any]) -> None:
        self.values = values

    def get(self, key: str) -> Any:
        from turnstone.core.settings_registry import SETTINGS

        return self.values.get(key, SETTINGS[key].default)


def _wire_announce(
    adapter: CoordinatorAdapter,
    monkeypatch: Any,
    *,
    on: bool = True,
    state: Any = None,
) -> tuple[Any, list[str]]:
    """A voice coordinator with a real nudge queue and a recorded wake."""
    from turnstone.console import coordinator_adapter as mod
    from turnstone.core.nudge_queue import NudgeQueue
    from turnstone.core.workstream import WorkstreamState

    _wire(adapter, persona="voice")
    coord_ws = adapter._manager.get(_COORD)
    session = MagicMock()
    session._nudge_queue = NudgeQueue()
    session._config_store = _Store({"audio.voice_announce_reports": on})
    coord_ws.session = session
    coord_ws.state = state if state is not None else WorkstreamState.IDLE
    woken: list[str] = []
    monkeypatch.setattr(
        mod, "wake_workstream_if_pending", lambda ws, **kw: woken.append(kw.get("trigger", ""))
    )
    return session, woken


class TestAnnounce:
    def test_setting_is_registered_off_with_help_and_docs(self) -> None:
        from turnstone.core.settings_registry import validate_key
        from turnstone.core.voice_config import VOICE_DOCS_URL

        d = validate_key("audio.voice_announce_reports")
        assert d.default is False
        assert d.help
        assert d.reference_url == VOICE_DOCS_URL + "#announcing-finished-agents"

    def test_an_idle_session_is_woken_with_a_one_line_offer(
        self, storage: Any, monkeypatch: Any
    ) -> None:
        _seed_child(storage)
        adapter = _adapter(storage)
        session, woken = _wire_announce(adapter, monkeypatch)

        _state(adapter, "running")
        _state(adapter, "idle")

        assert woken == ["voice-report"]
        entries = session._nudge_queue.drain(frozenset({"wake"}))
        assert len(entries) == 1
        nudge_type, text, meta = entries[0]
        assert nudge_type == "voice_reports"
        assert "Research the market" in text
        assert "ask" in text.lower()
        # The announcement never carries the body: the user chooses to hear it.
        assert "The research is done." not in text
        assert meta and meta.get("report_id")

    def test_setting_off_announces_nothing(self, storage: Any, monkeypatch: Any) -> None:
        _seed_child(storage)
        adapter = _adapter(storage)
        session, woken = _wire_announce(adapter, monkeypatch, on=False)

        _state(adapter, "running")
        _state(adapter, "idle")

        assert woken == []
        assert session._nudge_queue.drain(frozenset({"wake"})) == []
        # The report is still saved for the next spoken turn.
        assert len(storage.list_voice_reports(_COORD, None)) == 1

    def test_a_busy_session_is_not_interrupted(self, storage: Any, monkeypatch: Any) -> None:
        from turnstone.core.workstream import WorkstreamState

        _seed_child(storage)
        adapter = _adapter(storage)
        session, woken = _wire_announce(adapter, monkeypatch, state=WorkstreamState.RUNNING)

        _state(adapter, "running")
        _state(adapter, "idle")

        assert woken == []
        assert session._nudge_queue.drain(frozenset({"wake"})) == []

    def test_an_offer_already_made_drops_the_queued_announcement(
        self, storage: Any, monkeypatch: Any
    ) -> None:
        """The user spoke first: the report was offered on that turn, so the
        queued announcement must not repeat it."""
        _seed_child(storage)
        adapter = _adapter(storage)
        session, _woken = _wire_announce(adapter, monkeypatch)

        _state(adapter, "running")
        _state(adapter, "idle")
        report = storage.list_voice_reports(_COORD, None)[0]
        storage.update_voice_report_state(report["report_id"], "offered")

        # drain() re-checks valid_until at delivery and drops the stale entry.
        assert session._nudge_queue.drain(frozenset({"wake"})) == []

    def test_text_coordinators_are_never_announced(self, storage: Any, monkeypatch: Any) -> None:
        from turnstone.console import coordinator_adapter as mod

        _seed_child(storage)
        adapter = _adapter(storage)
        _wire(adapter, persona="coordinator")
        woken: list[str] = []
        monkeypatch.setattr(mod, "wake_workstream_if_pending", lambda ws, **kw: woken.append("x"))

        _state(adapter, "running")
        _state(adapter, "idle")

        assert woken == []

    def test_a_failing_wake_never_breaks_capture(self, storage: Any, monkeypatch: Any) -> None:
        from turnstone.console import coordinator_adapter as mod

        _seed_child(storage)
        adapter = _adapter(storage)
        _wire_announce(adapter, monkeypatch)

        def _boom(ws: Any, **kw: Any) -> None:
            raise RuntimeError("wake down")

        monkeypatch.setattr(mod, "wake_workstream_if_pending", _boom)
        _state(adapter, "running")
        _state(adapter, "idle")

        assert len(storage.list_voice_reports(_COORD, None)) == 1
