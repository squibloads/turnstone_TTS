"""Tests for the voice persona's per-turn spawn guard.

A voice coordinator hears spoken turns, so a passing aside can sound like a
request.  It may therefore start only ``coordinator.voice_max_agents_per_turn``
children per genuine user turn, and an unnamed child defaults to
``coordinator.voice_child_model``.  Both rules key off the persona stamp, so
the tests build the session the same way the console factory does.
"""

from __future__ import annotations

import itertools
import json
import re
import threading
from typing import Any
from unittest.mock import MagicMock

import pytest

from tests._session_helpers import prepare_call
from turnstone.core.personas import PersonaSnapshot
from turnstone.core.session import (
    ChatSession,
    _GenuineUserTurnPlan,
    _voice_explicit_agent_count,
)
from turnstone.core.settings_registry import SETTINGS
from turnstone.prompts import ClientType


class _StubUI:
    """Minimal SessionUI that records signals without doing anything with them."""

    def __init__(self) -> None:
        self._user_id = "user-1"
        self.infos: list[str] = []
        self.errors: list[str] = []
        self.tool_results: list[tuple[str, str, str, bool]] = []

    def on_info(self, msg: str) -> None:
        self.infos.append(msg)

    def on_error(self, msg: str) -> None:
        self.errors.append(msg)

    def on_tool_result(
        self,
        call_id: str,
        name: str,
        output: str,
        is_error: bool = False,
        preview: dict[str, Any] | None = None,
    ) -> None:
        self.tool_results.append((call_id, name, output, is_error))

    # Other SessionUI methods — only stubs, not exercised here.
    def on_turn_start(self) -> None:
        pass

    def on_turn_end(self) -> None:
        pass

    def on_stream_start(self) -> None:
        pass

    def on_stream_end(self) -> None:
        pass

    def on_message_delta(self, delta: str) -> None:
        pass

    def on_reasoning_delta(self, delta: str) -> None:
        pass

    def on_tool_call(self, call_id: str, name: str, header: str, preview: str) -> None:
        pass

    def on_completion(self, content: str) -> None:
        pass

    def on_attention(self, header: str, preview: str = "") -> None:
        pass

    def on_state_change(self, state: str) -> None:
        pass

    def approve_tools(self, items: list) -> tuple[bool, str | None]:
        return True, None

    def wait_for_approval(
        self,
        call_id: str,
        name: str,
        header: str,
        preview: str,
        *,
        label: str = "",
    ) -> tuple[bool, str | None]:
        return True, None


class _FakeConfigStore:
    """Read side of ConfigStore, including registry defaults for unset keys."""

    def __init__(self, values: dict[str, Any] | None = None) -> None:
        self._values = dict(values or {})

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._values:
            return self._values[key]
        defn = SETTINGS.get(key)
        return defn.default if defn is not None else default

    def stored_keys(self) -> frozenset[str]:
        return frozenset(self._values)


def _voice_persona() -> PersonaSnapshot:
    return PersonaSnapshot(name="voice", prompt="", tools=None, mcp=True, memory=True)


def _make_session(
    monkeypatch,
    *,
    voice: bool,
    settings: dict[str, Any] | None = None,
) -> tuple[ChatSession, MagicMock, _StubUI]:
    """Build a coordinator ChatSession with a mocked CoordinatorClient."""
    monkeypatch.setattr(ChatSession, "_load_skills", lambda self: None)
    monkeypatch.setattr(ChatSession, "_init_system_messages", lambda self: None)
    monkeypatch.setattr(ChatSession, "_save_config", lambda self: None)

    ui = _StubUI()
    coord_client = MagicMock()
    sess = ChatSession(
        client=MagicMock(),
        model="gpt-test",
        ui=ui,  # type: ignore[arg-type]
        instructions=None,
        temperature=0.0,
        max_tokens=1024,
        tool_timeout=30,
        context_window=16384,
        ws_id="coord-voice",
        user_id="user-1",
        client_type=ClientType.WEB,
        kind="coordinator",
        coord_client=coord_client,
        config_store=_FakeConfigStore(settings),
        persona_snapshot=_voice_persona() if voice else None,
    )
    return sess, coord_client, ui


def _tc(name: str, args: dict[str, Any], call_id: str = "call-1") -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def _spawn_result(ws_id: str = "child-1") -> dict[str, Any]:
    return {"ws_id": ws_id, "name": "kid", "node_id": "node-1", "status": 200}


def _batch_args(count: int, *, requested: bool | None = None) -> dict[str, Any]:
    args: dict[str, Any] = {
        "children": [{"initial_message": f"task {idx}"} for idx in range(count)]
    }
    if requested is not None:
        args["user_requested_count"] = requested
    return args


def _append_user_turn(sess: ChatSession, text: str = "next question") -> None:
    """Admit one genuine USER turn through the same funnel production uses."""
    sess._append_genuine_user_turn(
        _GenuineUserTurnPlan(content=text, principal_id="user-1", memory_pointer=""),
        (),
        deferred_persistence=[],
    )


# ---------------------------------------------------------------------------
# Per-turn cap
# ---------------------------------------------------------------------------


def test_voice_second_spawn_in_same_turn_is_denied(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = _spawn_result()

    first = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    assert "error" not in first
    sess._exec_spawn_workstream(first)

    second = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "two"}))
    assert "error" in second
    assert "at most 1 agent" in second["error"]
    assert "Ask the user" in second["error"]
    # No user_requested_count on the call: ask the user, do not ask them to
    # name a number the message never contained.
    assert "Ask the user before starting another." in second["error"]
    assert "user_requested_count" not in second["error"]
    assert second.get("needs_approval") is not True
    # Refused before any child was created.
    assert coord.spawn.call_count == 1


def test_voice_unbacked_flag_is_told_how_a_count_has_to_be_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The flag was set, but the user's words did not name a count.  The
    user's go-ahead is enough for one more agent, because their next message
    opens a new turn; the refusal adds what a wider turn needs, since the
    model thought it already had one."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = _spawn_result()
    _append_user_turn(sess, "go ahead")

    first = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    assert "error" not in first
    sess._exec_spawn_workstream(first)

    second = prepare_call(
        sess, _tc("spawn_workstream", {"initial_message": "two", "user_requested_count": True})
    )
    assert "error" in second
    assert "has already started 1" in second["error"]
    assert "Ask the user before starting another." in second["error"]
    assert "with the word agents" in second["error"]
    assert '"2 agents"' in second["error"]
    assert "user_requested_count" in second["error"]
    assert "confirm the number" not in second["error"]
    assert coord.spawn.call_count == 1

    _append_user_turn(sess, "yes")
    third = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "two"}, "call-3"))
    assert "error" not in third


def test_voice_budget_resets_on_a_genuine_user_turn(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = _spawn_result()

    first = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    sess._exec_spawn_workstream(first)
    denied = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "two"}))
    assert "error" in denied

    _append_user_turn(sess)

    allowed = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "three"}))
    assert "error" not in allowed
    sess._exec_spawn_workstream(allowed)
    assert coord.spawn.call_count == 2


def test_voice_wake_turn_does_not_reset_the_budget(monkeypatch):
    """Only genuine USER turns open a fresh budget; a wake's synthetic row doesn't."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = _spawn_result()

    first = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    sess._exec_spawn_workstream(first)

    sess._append_user_turn("", (), from_wake=True, deferred_persistence=[])

    denied = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "two"}))
    assert "error" in denied
    assert coord.spawn.call_count == 1


def test_voice_exec_guard_catches_two_calls_prepared_before_any_exec(monkeypatch):
    """Prepare-time checks alone can't see a sibling tool call in the same
    assistant message — both prepare at count 0.  Exec re-checks."""
    sess, coord, ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = _spawn_result()

    first = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}, "call-1"))
    second = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "two"}, "call-2"))
    assert "error" not in first and "error" not in second

    sess._exec_spawn_workstream(first)
    _call_id, output = sess._exec_spawn_workstream(second)

    assert "at most 1 agent" in output
    assert coord.spawn.call_count == 1
    assert ui.tool_results[-1][3] is True  # is_error


def test_voice_batch_over_cap_is_denied_whole(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)

    item = prepare_call(
        sess,
        _tc(
            "spawn_batch",
            {"children": [{"initial_message": "a"}, {"initial_message": "b"}]},
        ),
    )
    assert "error" in item
    assert "at most 1 agent" in item["error"]
    assert "whole batch" in item["error"]
    assert item.get("needs_approval") is not True
    assert coord.spawn.call_count == 0


def test_voice_batch_over_cap_at_exec_is_denied_whole(monkeypatch):
    """The same sibling-call race as singles: a one-child batch prepared at
    count 0 must not spawn when the budget is gone by exec time."""
    sess, coord, ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = _spawn_result()

    filler = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    batch = prepare_call(
        sess,
        _tc(
            "spawn_batch",
            {"children": [{"initial_message": "a"}]},
            "call-batch",
        ),
    )
    assert "error" not in batch

    sess._exec_spawn_workstream(filler)
    _call_id, output = sess._exec_spawn_batch(batch)

    assert "whole batch" in output
    assert coord.spawn.call_count == 1
    assert ui.tool_results[-1][3] is True


def test_voice_failed_child_releases_its_slot(monkeypatch):
    """A spawn that never starts must give its reserved slot back: the turn's
    budget counts children that exist, not attempts."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = {"error": "upstream unavailable", "status": 502}

    failed = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    sess._exec_spawn_workstream(failed)
    assert sess._voice_spawns_this_turn == 0

    coord.spawn.return_value = _spawn_result("child-2")
    allowed = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "two"}))
    assert "error" not in allowed
    _call_id, output = sess._exec_spawn_workstream(allowed)
    assert "child-2" in output
    assert coord.spawn.call_count == 2

    denied = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "three"}))
    assert "error" in denied


def _spawn_that_fails_when_told(coord: MagicMock) -> tuple[threading.Event, threading.Event]:
    """Make ``coord.spawn`` wait for the second event, then fail; the first
    event says the request is out."""
    sent = threading.Event()
    answer = threading.Event()

    def _spawn(**_kwargs):
        sent.set()
        assert answer.wait(5)
        return {"error": "upstream unavailable", "status": 502}

    coord.spawn.side_effect = _spawn
    return sent, answer


def _start_one_agent_in_a_new_turn(sess: ChatSession, coord: MagicMock) -> None:
    _append_user_turn(sess)
    coord.spawn.side_effect = None
    coord.spawn.return_value = _spawn_result("child-new")
    new = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "new turn"}, "call-2"))
    assert "error" not in new
    sess._exec_spawn_workstream(new)
    assert sess._voice_spawns_this_turn == 1


def test_voice_spawn_from_an_abandoned_turn_cannot_free_the_next_turns_slot(monkeypatch):
    """A force-cancel abandons a tool thread whose spawn is still out, and the
    next user turn reopens the budget.  When the old spawn then fails, its
    release belongs to a turn that is over: it must not free the slot the new
    turn has taken, or that turn could start one agent more than the cap."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    sent, answer = _spawn_that_fails_when_told(coord)
    old = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "old turn"}))
    worker = threading.Thread(target=sess._exec_spawn_workstream, args=(old,))
    worker.start()
    assert sent.wait(5)

    _start_one_agent_in_a_new_turn(sess, coord)

    answer.set()
    worker.join(5)
    assert not worker.is_alive()
    assert sess._voice_spawns_this_turn == 1
    denied = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "extra"}, "call-3"))
    assert "error" in denied


def test_voice_batch_from_an_abandoned_turn_cannot_free_the_next_turns_slot(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    sent, answer = _spawn_that_fails_when_told(coord)
    old = prepare_call(sess, _tc("spawn_batch", {"children": [{"initial_message": "old turn"}]}))
    assert "error" not in old
    worker = threading.Thread(target=sess._exec_spawn_batch, args=(old,))
    worker.start()
    assert sent.wait(5)

    _start_one_agent_in_a_new_turn(sess, coord)

    answer.set()
    worker.join(5)
    assert not worker.is_alive()
    assert sess._voice_spawns_this_turn == 1


def test_voice_spawn_from_an_abandoned_turn_cannot_take_the_next_turns_slot(monkeypatch):
    """The other half of the same race: the abandoned tool thread has not
    reserved yet when the next user turn reopens the budget.  Its spawn belongs
    to a turn that is over, so it starts nothing and costs the new turn nothing;
    it used to take the new turn's slot and never give it back."""
    sess, coord, ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = _spawn_result()
    old = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "old turn"}))
    assert "error" not in old

    _append_user_turn(sess)

    _call_id, output = sess._exec_spawn_workstream(old)
    assert "turn that asked for it is over" in output
    assert ui.tool_results[-1][3] is True  # is_error
    coord.spawn.assert_not_called()
    assert sess._voice_spawns_this_turn == 0
    _start_one_agent_in_a_new_turn(sess, coord)


def test_voice_batch_from_an_abandoned_turn_cannot_take_the_next_turns_slot(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = _spawn_result()
    old = prepare_call(sess, _tc("spawn_batch", {"children": [{"initial_message": "old turn"}]}))
    assert "error" not in old

    _append_user_turn(sess)

    _call_id, output = sess._exec_spawn_batch(old)
    assert "turn that asked for it is over" in output
    coord.spawn.assert_not_called()
    assert sess._voice_spawns_this_turn == 0
    _start_one_agent_in_a_new_turn(sess, coord)


def test_voice_batch_releases_slots_for_children_that_never_start(monkeypatch):
    """Per-row denials inside an approved batch hand their slots back, so the
    count matches the children that actually exist."""
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_agents_per_turn": 2},
    )

    def _spawn(**kwargs):
        if kwargs["initial_message"] == "a":
            return {"error": "upstream unavailable", "status": 502}
        return _spawn_result("child-b")

    coord.spawn.side_effect = _spawn
    batch = prepare_call(
        sess,
        _tc(
            "spawn_batch",
            {"children": [{"initial_message": "a"}, {"initial_message": "b"}]},
        ),
    )
    sess._exec_spawn_batch(batch)

    assert sess._voice_spawns_this_turn == 1
    allowed = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "third"}))
    assert "error" not in allowed


def test_voice_batch_counts_each_child_against_the_cap(monkeypatch):
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_agents_per_turn": 2},
    )
    spawned: list[str] = []

    def _spawn(**kwargs):
        spawned.append(kwargs["initial_message"])
        return _spawn_result(f"child-{len(spawned)}")

    coord.spawn.side_effect = _spawn
    batch = prepare_call(
        sess,
        _tc(
            "spawn_batch",
            {"children": [{"initial_message": "a"}, {"initial_message": "b"}]},
        ),
    )
    assert "error" not in batch
    sess._exec_spawn_batch(batch)
    assert len(spawned) == 2

    denied = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "third"}))
    assert "error" in denied
    assert "at most 2 agents" in denied["error"]


def test_voice_batch_counts_only_children_that_started(monkeypatch):
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_agents_per_turn": 2},
    )

    def _spawn(**kwargs):
        if kwargs["initial_message"] == "a":
            return {"error": "upstream unavailable", "status": 502}
        return _spawn_result("child-b")

    coord.spawn.side_effect = _spawn
    batch = prepare_call(
        sess,
        _tc(
            "spawn_batch",
            {"children": [{"initial_message": "a"}, {"initial_message": "b"}]},
        ),
    )
    sess._exec_spawn_batch(batch)

    # One child actually started, so one slot remains in this turn.
    allowed = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "third"}))
    assert "error" not in allowed


def test_voice_cap_zero_denies_single_and_batch(monkeypatch):
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_agents_per_turn": 0},
    )

    single = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "go"}))
    assert "error" in single
    assert "no agents" in single["error"]

    batch = prepare_call(sess, _tc("spawn_batch", {"children": [{"initial_message": "a"}]}))
    assert "error" in batch
    assert "no agents" in batch["error"]
    assert coord.spawn.call_count == 0


# ---------------------------------------------------------------------------
# Default child model
# ---------------------------------------------------------------------------


def test_voice_omitted_model_uses_configured_child_model(monkeypatch):
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_child_model": "voice-child-alias"},
    )
    item = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "hi"}))
    assert item["model"] == "voice-child-alias"

    coord.spawn.return_value = _spawn_result()
    sess._exec_spawn_workstream(item)
    assert coord.spawn.call_args.kwargs["model"] == "voice-child-alias"


def test_voice_empty_model_arg_uses_configured_child_model(monkeypatch):
    sess, _coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_child_model": "voice-child-alias"},
    )
    item = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "hi", "model": "   "}))
    assert item["model"] == "voice-child-alias"


def test_voice_batch_rows_use_configured_child_model(monkeypatch):
    sess, _coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_child_model": "voice-child-alias"},
    )
    item = prepare_call(sess, _tc("spawn_batch", {"children": [{"initial_message": "a"}]}))
    assert item["children"][0]["model"] == "voice-child-alias"


def test_voice_explicit_model_is_never_overridden(monkeypatch):
    sess, _coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_child_model": "voice-child-alias"},
    )
    item = prepare_call(
        sess, _tc("spawn_workstream", {"initial_message": "hi", "model": "explicit-alias"})
    )
    assert item["model"] == "explicit-alias"


def test_voice_unset_child_model_setting_leaves_model_unset(monkeypatch):
    # Nothing stored: the registry default applies, and it names no alias, so
    # the agent starts on the normal default model instead of one this
    # deployment may not have.
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    item = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "hi"}))
    assert item["model"] == ""
    batch = prepare_call(sess, _tc("spawn_batch", {"children": [{"initial_message": "a"}]}))
    assert batch["children"][0]["model"] == ""

    coord.spawn.return_value = _spawn_result()
    sess._exec_spawn_workstream(item)
    assert coord.spawn.call_args.kwargs["model"] == ""


def test_voice_empty_child_model_setting_leaves_model_unset(monkeypatch):
    sess, _coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_child_model": ""},
    )
    item = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "hi"}))
    assert item["model"] == ""


# ---------------------------------------------------------------------------
# Non-voice coordinators are untouched
# ---------------------------------------------------------------------------


def test_plain_coordinator_is_unaffected_by_the_voice_guard(monkeypatch):
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=False,
        settings={
            "coordinator.voice_max_agents_per_turn": 0,
            "coordinator.voice_child_model": "voice-child-alias",
        },
    )
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")

    for idx, message in enumerate(("one", "two")):
        item = prepare_call(
            sess, _tc("spawn_workstream", {"initial_message": message}, f"call-{idx}")
        )
        assert "error" not in item
        assert item["model"] == ""
        sess._exec_spawn_workstream(item)

    assert coord.spawn.call_count == 2
    assert all(call.kwargs["model"] == "" for call in coord.spawn.call_args_list)


# ---------------------------------------------------------------------------
# Explicitly requested batches
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("chunk it up to four different agents", 4),
        ("start 4 agents", 4),
        ("please start four agents", 4),
        ("spawn four agents", 4),
        ("three separate agents", 3),
        ("one agent each", 1),
        ("hand one to each of the 3 agents", 3),
        ("spawn 10 agents", 10),
        ("one agent is enough for that", 1),
        ("my four kids, each one wants a snack", 0),
        ("use three agents each with five minute budget", 3),
        ("two agents and three agents", 0),
        ("four agents, then four agents", 4),
        ("back in five minutes", 0),
        ("start some agents", 0),
        ("do eleven agents", 0),
        ("four different researchers", 0),
        ("four kids want an agent", 0),
        ("", 0),
    ],
)
def test_voice_explicit_agent_count(message: str, expected: int) -> None:
    """Only a count directly before "agent(s)" licenses the requested ceiling.

    A number elsewhere in the sentence ("my four kids"), a standalone "each"
    and a second, different qualifying count (ambiguous) all read as no
    request rather than guessing which noun the speaker meant.
    """
    assert _voice_explicit_agent_count(message) == expected


@pytest.mark.parametrize("digits", [3, 20, 4300, 4301, 50_000])
def test_a_long_digit_run_is_not_a_count_and_cannot_raise(digits: int) -> None:
    """``int()`` refuses a decimal string past the interpreter's digit limit
    (4300 by default), and the message is the user's own text: a pasted
    number must read as "no count", never as an exception."""
    assert _voice_explicit_agent_count("9" * digits + " agents") == 0
    assert _voice_explicit_agent_count("start " + "0" * digits + "4 agents") == 0


def test_a_pasted_number_does_not_break_a_flagged_spawn(monkeypatch):
    """The guard reads the latest user turn when a spawn carries the flag.  A
    huge number in that turn falls back to the normal cap."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    _append_user_turn(sess, "what is " + "7" * 5000 + " agents")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))

    assert "at most 1 agent" in batch["error"]
    assert coord.spawn.call_count == 0


def test_voice_explicit_four_agent_batch_is_allowed(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "chunk it up to four different agents")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))

    assert "error" not in batch
    assert batch["needs_approval"] is True
    sess._exec_spawn_batch(batch)
    assert coord.spawn.call_count == 4


def test_voice_four_agent_batch_without_the_flag_is_refused(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    _append_user_turn(sess, "chunk it up to four different agents")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(4)))

    assert "error" in batch
    assert "at most 4 agents" in batch["error"]
    assert "whole batch" in batch["error"]
    # The user did name four, so there is nothing to ask them: the refusal
    # says the same batch starts once the call carries the flag.
    assert "At most 4 can start now, in a call that sets user_requested_count." in batch["error"]
    assert "sk the user" not in batch["error"]
    assert "with the word agents" not in batch["error"]
    assert coord.spawn.call_count == 0

    retry = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True), "call-2"))
    assert "error" not in retry


def test_voice_spawn_four_agents_batch_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    # "spawn four agents" is the count directly governing the cue; the batch
    # of four the model asks for is exactly what the user requested.
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "spawn four agents")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))

    assert "error" not in batch
    sess._exec_spawn_batch(batch)
    assert coord.spawn.call_count == 4


def test_voice_one_agent_request_caps_every_spawn_in_the_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # "one agent is enough" licenses one agent for the whole turn.  The flag
    # repeated on later spawn_workstream calls must not reopen the ceiling.
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "one agent is enough for that")

    for idx in range(4):
        item = prepare_call(
            sess,
            _tc(
                "spawn_workstream",
                {"initial_message": f"task {idx}", "user_requested_count": True},
                f"call-{idx}",
            ),
        )
        if idx == 0:
            assert "error" not in item
            sess._exec_spawn_workstream(item)
        else:
            assert "error" in item
            assert "at most 1 agent" in item["error"]

    assert coord.spawn.call_count == 1


def test_voice_four_kids_each_is_not_a_request(monkeypatch: pytest.MonkeyPatch) -> None:
    # "each" alone no longer ties the number to agents: the four children are
    # the subject of the sentence, not the fan-out the user asked for.
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    _append_user_turn(sess, "my four kids, each one wants a snack")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))

    assert "error" in batch
    assert "at most 1 agent" in batch["error"]
    assert coord.spawn.call_count == 0


def test_voice_three_agents_with_a_five_minute_budget_is_three(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The five minutes belong to the budget, not to the agent count: three is
    # the request, and the turn's budget is that count, not the ceiling.
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "use three agents each with five minute budget")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(3, requested=True)))
    assert "error" not in batch
    sess._exec_spawn_batch(batch)
    assert coord.spawn.call_count == 3

    denied = prepare_call(
        sess, _tc("spawn_workstream", {"initial_message": "another", "user_requested_count": True})
    )
    assert "error" in denied
    assert "at most 3 agents" in denied["error"]


def test_voice_flag_without_a_count_in_the_user_message_is_refused(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    _append_user_turn(sess, "go ahead and chunk it up")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))

    assert "error" in batch
    assert "at most 1 agent" in batch["error"]
    assert "At most 1 can start now." in batch["error"]
    assert "with the word agents" in batch["error"]
    assert '"4 agents"' in batch["error"]
    assert "user_requested_count" in batch["error"]
    assert coord.spawn.call_count == 0


def _refusal(count: int, *, batch: bool, flagged: bool = False, **state: int) -> str:
    """The refusal for one state, with the defaults of a fresh turn."""
    base = state.get("base", 1)
    ceiling = state.get("ceiling", 4)
    named = state.get("named", 0)
    turn_cap = max(base, min(named, ceiling)) if base > 0 else 0
    reach = max(base, min(ceiling, 10)) if base > 0 else 0
    return ChatSession._voice_spawn_refusal(
        count,
        batch=batch,
        flagged=flagged,
        base=base,
        turn_cap=turn_cap,
        reach=reach,
        started=state.get("started", 0),
    )


def test_the_refusal_says_how_the_count_must_be_said() -> None:
    """A spoken "yes" or "four" names no count the guard can find, so a batch
    sent again after that reply is refused again.  The refusal tells the model
    what the user has to say."""
    single = _refusal(1, batch=False, flagged=True, started=1)
    batch = _refusal(4, batch=True, flagged=True)
    for text in (single, batch):
        assert "with the word agents" in text
        assert "user_requested_count" in text
    assert '"2 agents"' in single
    assert '"4 agents"' in batch
    # A batch names its number by its size, flag or no flag.
    assert '"4 agents"' in _refusal(4, batch=True)
    # One more agent without the flag has no number: the go-ahead is enough.
    plain = _refusal(1, batch=False, started=1)
    assert "with the word agents" not in plain
    assert "user_requested_count" not in plain
    assert plain.endswith("Ask the user before starting another.")


@pytest.mark.parametrize(
    ("reply", "allowed"),
    [("yes", False), ("four", False), ("yeah, do four", False), ("yes, four agents", True)],
)
def test_only_a_reply_that_says_the_count_with_agents_passes_the_retry(
    monkeypatch, reply: str, allowed: bool
) -> None:
    """The contract the refusal describes: the count is taken from the user's
    own words, and only next to "agents"."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "go ahead and chunk it up")
    first = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))
    assert "error" in first

    _append_user_turn(sess, reply)
    retry = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True), call_id="c2"))

    assert ("error" not in retry) is allowed


def test_a_batch_over_the_ceiling_is_not_asked_for_again(monkeypatch):
    """Naming a count buys at most coordinator.voice_max_requested_agents.  A
    refusal that had the user say the same number again would be answered by
    the same refusal every time, so it names the most a turn can start."""
    sess, _coord, _ui = _make_session(monkeypatch, voice=True)
    _append_user_turn(sess, "start six agents")

    refused = prepare_call(sess, _tc("spawn_batch", _batch_args(6, requested=True)))

    assert "error" in refused
    assert '"6 agents"' not in refused["error"]
    assert "confirm the number" not in refused["error"]
    assert "at most 4 agents" in refused["error"]
    assert "The most one turn can start is 4." in refused["error"]
    assert "At most 4 can start now, in a call that sets user_requested_count." in refused["error"]
    assert "whole batch" in refused["error"]
    # What the refusal allows does start, in the same turn.
    retry = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True), call_id="c2"))
    assert "error" not in retry


def test_an_unbacked_batch_over_the_ceiling_is_told_the_count_that_works(monkeypatch):
    sess, _coord, _ui = _make_session(monkeypatch, voice=True)
    _append_user_turn(sess, "go ahead and chunk it up")

    refused = prepare_call(sess, _tc("spawn_batch", _batch_args(6, requested=True)))

    assert "error" in refused
    assert "at most 1 agent this turn" in refused["error"]
    assert "At most 1 can start now." in refused["error"]
    assert "The most one turn can start is 4." in refused["error"]
    assert '"6 agents"' not in refused["error"]
    assert '"4 agents"' in refused["error"]

    _append_user_turn(sess, "four agents then")
    retry = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True), call_id="c2"))
    assert "error" not in retry


def test_a_single_spawn_at_the_ceiling_is_not_told_to_ask_for_one_more(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "start six agents")
    for idx in range(4):
        call = prepare_call(
            sess,
            _tc(
                "spawn_workstream",
                {"initial_message": f"task {idx}", "user_requested_count": True},
                call_id=f"c{idx}",
            ),
        )
        assert "error" not in call
        sess._exec_spawn_workstream(call)

    fifth = prepare_call(
        sess,
        _tc(
            "spawn_workstream",
            {"initial_message": "task 4", "user_requested_count": True},
            call_id="c4",
        ),
    )

    assert "error" in fifth
    assert "at most 4 agents" in fifth["error"]
    assert "has already started 4" in fifth["error"]
    assert '"5 agents"' not in fifth["error"]
    assert "Ask the user before starting another" in fifth["error"]
    assert "Naming a larger number does not raise that." in fifth["error"]


@pytest.mark.parametrize(
    ("state", "example"),
    [
        ({"started": 1}, '"2 agents"'),
        ({"named": 3, "started": 3}, '"4 agents"'),
        ({"named": 4, "started": 4}, None),
        ({"base": 10, "ceiling": 10, "started": 10}, None),
        ({"ceiling": 0, "started": 1}, None),
    ],
)
def test_the_single_refusal_only_names_a_count_that_can_pass(
    state: dict[str, int], example: str | None
) -> None:
    text = _refusal(1, batch=False, flagged=True, **state)
    if example is None:
        assert "with the word agents" not in text
        assert ' agents"' not in text
        assert "Naming a larger number does not raise that." in text
    else:
        assert example in text


@pytest.mark.parametrize(
    ("settings", "reach"),
    [
        ({}, 4),
        ({"coordinator.voice_max_requested_agents": 0}, 1),
        ({"coordinator.voice_max_requested_agents": 99}, 10),
        (
            {
                "coordinator.voice_max_agents_per_turn": 6,
                "coordinator.voice_max_requested_agents": 4,
            },
            6,
        ),
        ({"coordinator.voice_max_agents_per_turn": 0}, 0),
    ],
)
def test_the_most_a_named_count_can_start(
    monkeypatch, settings: dict[str, Any], reach: int
) -> None:
    """The ceiling, never above the largest count the parser reads, never
    below the normal cap, and nothing when voice sessions start no agents."""
    sess, _coord, _ui = _make_session(monkeypatch, voice=True, settings=settings)
    assert sess._voice_spawn_reach() == reach


def test_voice_flag_count_below_the_batch_size_is_refused(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    _append_user_turn(sess, "start two agents")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))

    assert "error" in batch
    # The two the user named are the turn's budget; four need the user to say
    # four.
    assert "at most 2 agents" in batch["error"]
    assert "At most 2 can start now, in a call that sets user_requested_count." in batch["error"]
    assert '"4 agents"' in batch["error"]
    assert coord.spawn.call_count == 0

    two = prepare_call(sess, _tc("spawn_batch", _batch_args(2, requested=True), "call-2"))
    assert "error" not in two


def test_voice_batch_above_the_requested_ceiling_is_refused(monkeypatch):
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_requested_agents": 4},
    )
    _append_user_turn(sess, "start five agents")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(5, requested=True)))

    assert "error" in batch
    assert "at most 4 agents" in batch["error"]
    assert "whole batch" in batch["error"]
    assert coord.spawn.call_count == 0


def test_voice_flag_widens_the_single_spawn_budget(monkeypatch):
    """An explicit count applies to spawn_workstream too, not just batches."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")

    first = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    sess._exec_spawn_workstream(first)

    _append_user_turn(sess, "start one more agent")
    second = prepare_call(
        sess, _tc("spawn_workstream", {"initial_message": "two", "user_requested_count": True})
    )
    assert "error" not in second
    sess._exec_spawn_workstream(second)
    assert coord.spawn.call_count == 2


def test_voice_cap_zero_still_refuses_everything(monkeypatch):
    """The operator's off switch is not reopened by an explicit request."""
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_agents_per_turn": 0},
    )
    _append_user_turn(sess, "start four agents")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))
    assert "error" in batch
    assert "no agents" in batch["error"]

    single = prepare_call(
        sess, _tc("spawn_workstream", {"initial_message": "go", "user_requested_count": True})
    )
    assert "error" in single
    assert "no agents" in single["error"]
    assert coord.spawn.call_count == 0


def test_voice_non_numeric_requested_ceiling_falls_back_to_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A corrupted row must neither crash the read nor widen the budget past
    # the registry default: "lots" behaves exactly like an unset key.
    default = int(SETTINGS["coordinator.voice_max_requested_agents"].default)
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_requested_agents": "lots"},
    )
    assert sess._voice_max_requested_agents() == default
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "spawn four agents")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(default, requested=True)))
    assert "error" not in batch
    sess._exec_spawn_batch(batch)
    assert coord.spawn.call_count == default

    denied = prepare_call(
        sess, _tc("spawn_workstream", {"initial_message": "more", "user_requested_count": True})
    )
    assert "error" in denied
    assert f"at most {default} agents" in denied["error"]


def test_voice_requested_ceiling_zero_refuses_a_wider_batch(monkeypatch):
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={
            "coordinator.voice_max_agents_per_turn": 1,
            "coordinator.voice_max_requested_agents": 0,
        },
    )
    _append_user_turn(sess, "start four agents")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))

    assert "error" in batch
    assert "at most 1 agent" in batch["error"]
    assert coord.spawn.call_count == 0


def test_voice_requested_ceiling_zero_still_runs_a_flagged_spawn_within_the_cap(monkeypatch):
    """Zero only stops the widening: a flagged spawn that fits the normal cap
    is an ordinary spawn."""
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_requested_agents": 0},
    )
    coord.spawn.return_value = _spawn_result()
    _append_user_turn(sess, "start one agent")

    single = prepare_call(
        sess, _tc("spawn_workstream", {"initial_message": "look", "user_requested_count": True})
    )

    assert "error" not in single
    sess._exec_spawn_workstream(single)
    assert coord.spawn.call_count == 1


def test_voice_explicit_budget_resets_on_the_next_user_turn(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "start four agents")

    first = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True), "call-1"))
    assert "error" not in first
    sess._exec_spawn_batch(first)
    assert coord.spawn.call_count == 4

    denied = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True), "call-2"))
    assert "error" in denied
    assert "at most 4 agents" in denied["error"]

    _append_user_turn(sess, "start four more agents")
    second = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True), "call-3"))
    assert "error" not in second
    sess._exec_spawn_batch(second)
    assert coord.spawn.call_count == 8


def test_plain_coordinator_ignores_user_requested_count(monkeypatch):
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=False,
        settings={
            "coordinator.voice_max_agents_per_turn": 0,
            "coordinator.voice_max_requested_agents": 0,
        },
    )
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")

    batch = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))
    assert "error" not in batch
    sess._exec_spawn_batch(batch)
    assert coord.spawn.call_count == 4


def test_voice_batch_sent_at_once_releases_every_kind_of_non_start(monkeypatch):
    """spawn_batch sends its creates concurrently (#1457); a child that raised,
    errored or came back without a ws_id still hands its slot back, and only
    the child that exists keeps one."""
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_agents_per_turn": 4},
    )

    def _spawn(**kwargs):
        msg = kwargs["initial_message"]
        if msg == "raises":
            raise RuntimeError("node vanished")
        if msg == "errors":
            return {"error": "upstream unavailable", "status": 502}
        if msg == "no-id":
            return {"name": "kid", "node_id": "node-1"}
        return _spawn_result("child-ok")

    coord.spawn.side_effect = _spawn
    batch = prepare_call(
        sess,
        _tc(
            "spawn_batch",
            {
                "children": [
                    {"initial_message": "raises"},
                    {"initial_message": "errors"},
                    {"initial_message": "no-id"},
                    {"initial_message": "ok"},
                ]
            },
        ),
    )
    _call_id, output = sess._exec_spawn_batch(batch)

    assert len(json.loads(output)["denied"]) == 3
    assert sess._voice_spawns_this_turn == 1


def test_voice_single_spawn_without_ws_id_releases_its_slot(monkeypatch):
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = {"name": "kid", "node_id": "node-1"}

    item = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    _call_id, output = sess._exec_spawn_workstream(item)

    assert "no ws_id" in output
    assert sess._voice_spawns_this_turn == 0


def _closed_result(ws_id: str = "child-1") -> dict[str, Any]:
    """1.9.2: the child was closed while being created and never took its message."""
    return {**_spawn_result(ws_id), "initial_message_status": "refused_closed"}


def test_voice_child_closed_before_its_first_message_releases_its_slot(monkeypatch):
    """1.9.2 tells the model to spawn a refused_closed child again.  That child
    never started any work, so the budget must allow the respawn it asks for."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = _closed_result()

    first = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    _call_id, output = sess._exec_spawn_workstream(first)
    reply = json.loads(output)
    assert reply["initial_message_status"] == "refused_closed"
    assert "spawn it again" in reply["note"]
    assert sess._voice_spawns_this_turn == 0

    coord.spawn.return_value = _spawn_result("child-2")
    again = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    assert "error" not in again
    _call_id, output = sess._exec_spawn_workstream(again)
    assert "child-2" in output
    assert coord.spawn.call_count == 2
    assert sess._voice_spawns_this_turn == 1


def test_voice_child_created_without_its_message_keeps_its_slot(monkeypatch):
    # queue_full: the child exists and takes its message by send_to_workstream.
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.return_value = {**_spawn_result(), "initial_message_status": "queue_full"}

    item = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one"}))
    sess._exec_spawn_workstream(item)

    assert sess._voice_spawns_this_turn == 1
    assert "error" in prepare_call(sess, _tc("spawn_workstream", {"initial_message": "two"}))


def test_voice_batch_row_closed_before_its_first_message_releases_its_slot(monkeypatch):
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_agents_per_turn": 2},
    )

    def _spawn(**kwargs):
        if kwargs["initial_message"] == "a":
            return _closed_result("child-a")
        return _spawn_result("child-b")

    coord.spawn.side_effect = _spawn
    batch = prepare_call(
        sess,
        _tc(
            "spawn_batch",
            {"children": [{"initial_message": "a"}, {"initial_message": "b"}]},
        ),
    )
    _call_id, output = sess._exec_spawn_batch(batch)

    statuses = [row.get("initial_message_status") for row in json.loads(output)["results"].values()]
    assert statuses.count("refused_closed") == 1
    assert sess._voice_spawns_this_turn == 1
    again = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "a"}))
    assert "error" not in again


def test_voice_skill_refused_at_exec_costs_no_slot(monkeypatch):
    """1.9.0 re-checks a child's skill after the approval wait; a refusal there
    must not spend the voice budget, for a single spawn or a batch row."""
    sess, coord, _ui = _make_session(
        monkeypatch,
        voice=True,
        settings={"coordinator.voice_max_agents_per_turn": 2},
    )
    coord.spawn.return_value = _spawn_result()
    single = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "one", "skill": "s"}))
    batch = prepare_call(
        sess, _tc("spawn_batch", {"children": [{"initial_message": "a", "skill": "s"}]}, "call-b")
    )
    assert "error" not in single and "error" not in batch

    monkeypatch.setattr(sess, "_principal_load_only_denial", lambda name: "skill now high-risk")
    _call_id, output = sess._exec_spawn_workstream(single)
    assert "high-risk" in output
    sess._exec_spawn_batch(batch)

    assert coord.spawn.call_count == 0
    assert sess._voice_spawns_this_turn == 0


# ---------------------------------------------------------------------------
# What a refusal says
# ---------------------------------------------------------------------------


def test_a_batch_over_the_cap_is_told_what_can_start_now(monkeypatch):
    """ "Start one researcher and one engineer" names no count, so at the
    default cap the batch of two is refused.  "Ask the user before starting
    another" led nowhere from there: the user says yes and the same batch is
    refused again.  The refusal says what does start, and what the user has to
    say for both at once."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "start one researcher and one engineer")

    refused = prepare_call(sess, _tc("spawn_batch", _batch_args(2)))

    assert "error" in refused
    assert "At most 1 can start now." in refused["error"]
    assert '"2 agents"' in refused["error"]
    assert "Ask the user before starting another" not in refused["error"]

    one = prepare_call(sess, _tc("spawn_workstream", {"initial_message": "research"}, "call-2"))
    assert "error" not in one
    sess._exec_spawn_workstream(one)

    _append_user_turn(sess, "yes, two agents")
    both = prepare_call(sess, _tc("spawn_batch", _batch_args(2, requested=True), "call-3"))
    assert "error" not in both


def test_a_refusal_counts_the_agents_the_turn_already_started(monkeypatch):
    """One of the four the user named is running, so a batch of four more is
    over the budget.  The refusal used to state the cap and ask the user to
    confirm "4 agents", which they had just said; it says how many are left."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "start four agents")
    first = prepare_call(
        sess, _tc("spawn_workstream", {"initial_message": "one", "user_requested_count": True})
    )
    sess._exec_spawn_workstream(first)

    refused = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True), "call-2"))

    assert "error" in refused
    assert "at most 4 agents this turn and has already started 1" in refused["error"]
    assert "At most 3 can start now, in a call that sets user_requested_count." in refused["error"]
    assert '"4 agents"' not in refused["error"]

    rest = prepare_call(sess, _tc("spawn_batch", _batch_args(3, requested=True), "call-3"))
    assert "error" not in rest


def test_a_batch_past_the_named_count_is_told_what_that_count_starts(monkeypatch):
    """The user named two, which is also the ceiling, and the batch holds
    three.  Two start now; the refusal must not send the model back to the
    user for the "2 agents" they already said."""
    sess, _coord, _ui = _make_session(
        monkeypatch, voice=True, settings={"coordinator.voice_max_requested_agents": 2}
    )
    _append_user_turn(sess, "use two agents")

    refused = prepare_call(sess, _tc("spawn_batch", _batch_args(3, requested=True)))

    assert "error" in refused
    assert "At most 2 can start now, in a call that sets user_requested_count." in refused["error"]
    assert "The most one turn can start is 2." in refused["error"]
    assert "with the word agents" not in refused["error"]

    two = prepare_call(sess, _tc("spawn_batch", _batch_args(2, requested=True), "call-2"))
    assert "error" not in two


def test_a_used_up_turn_tells_a_batch_what_the_next_turn_needs(monkeypatch):
    """Four started, and the model wants four more.  The user's "yes" opens a
    new turn with the normal cap, so the refusal says now what that turn needs
    for four."""
    sess, coord, _ui = _make_session(monkeypatch, voice=True)
    coord.spawn.side_effect = lambda **kwargs: _spawn_result(f"child-{coord.spawn.call_count}")
    _append_user_turn(sess, "start four agents")
    first = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True)))
    sess._exec_spawn_batch(first)

    refused = prepare_call(sess, _tc("spawn_batch", _batch_args(4, requested=True), "call-2"))

    assert "error" in refused
    assert (
        "Nothing more can start this turn; ask the user before starting more." in (refused["error"])
    )
    assert '"4 agents"' in refused["error"]


_NOW = re.compile("At most ([0-9]+) can start now(, in a call that sets user_requested_count)?[.]")
_TURN = re.compile("Voice mode can start at most ([0-9]+) agents? this turn")
_STARTED = re.compile(" and has already started ([0-9]+)")
_MOST = re.compile("The most one turn can start is ([0-9]+)[.]")
_EXAMPLE = re.compile('"([0-9]+) agents"')
_NOTHING_SINGLE = "Ask the user before starting another."
_NOTHING_BATCH = "Nothing more can start this turn; ask the user before starting more."
_NO_HIGHER = "Naming a larger number does not raise that."
_SIZES = range(1, 12)


def _guard_allows(sess: ChatSession, count: int, *, batch: bool, flagged: bool) -> bool:
    """Ask the guard the way both spawn tools do at prepare time."""
    requested = sess._voice_requested_count_honoured(flagged, count)
    denial, _ = sess._voice_spawn_peek(count, batch=batch, requested=requested, flagged=flagged)
    return not denial


def _most_that_starts(sess: ChatSession) -> tuple[int, bool]:
    """Largest call the guard lets through now, and whether only a flagged
    call of that size gets through."""
    for size in reversed(_SIZES):
        plain = _guard_allows(sess, size, batch=True, flagged=False)
        if plain or _guard_allows(sess, size, batch=True, flagged=True):
            return size, not plain
    return 0, False


def test_every_refusal_is_true_of_the_guard(monkeypatch):
    """A refusal is the model's only account of the budget, and each sentence
    is an instruction it will follow.  So every number a refusal gives is
    checked against the guard itself, over every state the settings allow:
    what the turn can start, what it has started, what still starts now and
    whether that needs the flag, the most any turn starts, and that a count
    the user is asked to say does start when they say it."""
    sess, _coord, _ui = _make_session(monkeypatch, voice=True)
    store = sess._config_store._values  # type: ignore[union-attr]

    def state(base: int, ceiling: int, named: int, started: int) -> None:
        store["coordinator.voice_max_agents_per_turn"] = base
        store["coordinator.voice_max_requested_agents"] = ceiling
        sess._voice_named_agent_count = named
        sess._voice_spawns_this_turn = started

    refusals = 0
    grid = itertools.product(
        (0, 1, 2, 3, 10),  # coordinator.voice_max_agents_per_turn
        (0, 1, 2, 4, 10),  # coordinator.voice_max_requested_agents
        (0, 1, 2, 3, 4, 6, 10),  # the count the user named, 0 for none
        (0, 1, 2, 3, 4, 5, 10),  # agents this turn already started
        (1, 2, 3, 4, 5, 6, 10),  # size of the call
        (False, True),  # user_requested_count
        (False, True),  # spawn_batch or spawn_workstream
    )
    for base, ceiling, named, started, count, flagged, batch in grid:
        if not batch and count != 1:
            continue
        state(base, ceiling, named, started)
        where = f"{base=} {ceiling=} {named=} {started=} {count=} {flagged=} {batch=}"
        requested = sess._voice_requested_count_honoured(flagged, count)
        text, _ = sess._voice_spawn_peek(count, batch=batch, requested=requested, flagged=flagged)
        if not text:
            continue
        refusals += 1
        assert len(text) < 480 and "  " not in text and text.endswith("."), where
        if base == 0:
            assert text.startswith("Voice mode is set to start no agents"), where
            assert _most_that_starts(sess) == (0, False), where
            continue
        if batch:
            assert f"this batch would start {count}, so the whole batch was not started" in text, (
                where
            )

        # What still starts now, and whether it takes the flag.
        room, needs_flag = _most_that_starts(sess)
        now = _NOW.search(text)
        nothing = _NOTHING_BATCH if batch else _NOTHING_SINGLE
        if room:
            assert now is not None, f"{where}: {text}"
            assert (int(now[1]), bool(now[2])) == (room, needs_flag), f"{where}: {text}"
            assert nothing not in text, where
            if room == 1:
                assert _guard_allows(sess, 1, batch=False, flagged=needs_flag), where
        else:
            assert now is None and nothing in text, f"{where}: {text}"

        # What the turn has started.
        said_started = _STARTED.search(text)
        assert (int(said_started[1]) if said_started else 0) == started, f"{where}: {text}"

        # What the turn can start in all.
        state(base, ceiling, named, 0)
        turn_cap = _most_that_starts(sess)[0]
        said_turn = _TURN.search(text)
        assert said_turn is not None and int(said_turn[1]) == turn_cap, f"{where}: {text}"

        # The most any turn starts, whatever number the user says.
        reach = 0
        for other in range(11):
            state(base, ceiling, other, 0)
            reach = max(reach, _most_that_starts(sess)[0])
        assert reach == sess._voice_spawn_reach(), where
        most = _MOST.search(text)
        if most is not None:
            assert int(most[1]) == reach, f"{where}: {text}"
        if batch:
            assert (most is not None) == (count > reach), f"{where}: {text}"
        if _NO_HIGHER in text:
            assert turn_cap == reach, f"{where}: {text}"

        # A count the user is asked to say is one the parser reads, is more
        # than a turn starts without it, and does start in the turn they say
        # it in.
        examples = [int(found) for found in _EXAMPLE.findall(text)]
        assert len(examples) <= 1, f"{where}: {text}"
        for example in examples:
            assert base < example <= min(reach, 10), f"{where}: {text}"
            assert "with the word agents" in text and "user_requested_count" in text, where
            assert _voice_explicit_agent_count(f"{example} agents") == example
            state(base, ceiling, example, 0)
            assert _guard_allows(sess, example, batch=True, flagged=True), f"{where}: {text}"
            state(base, ceiling, 0, 0)
            assert not _guard_allows(sess, example, batch=True, flagged=True), f"{where}: {text}"
        if batch:
            # A batch the turn cannot hold names the count that would hold
            # it, unless the flag alone or the room left settles it this turn.
            want = min(count, reach)
            named_count_helps = count > room and (want > turn_cap or (room == 0 and want > base))
            assert examples == ([want] if named_count_helps else []), f"{where}: {text}"
            assert _NO_HIGHER not in text, where
        else:
            # One more agent needs only the go-ahead.  A call that set the
            # flag is also told what a wider turn takes, or that none exists.
            told = flagged and room == 0
            wider = [turn_cap + 1] if told and turn_cap < reach else []
            assert examples == wider, f"{where}: {text}"
            assert (_NO_HIGHER in text) == (told and turn_cap == reach), f"{where}: {text}"

    assert refusals > 2000
