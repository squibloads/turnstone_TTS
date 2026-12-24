"""The hands-free voice loop (``shared_static/voice_loop.js``).

The module is DOM-free by design, so these tests run the shipped source
directly under node (imports stripped) with recording callbacks: every state
transition, every mic start/stop, and the order of ``setStatus`` calls.  The
races that matter are the two completion orders — playback done before the
coordinator goes idle and the reverse — plus the turns that never speak.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests._js_harness_helpers import demodulize, node_skip, run_node_source

pytestmark = node_skip

_MODULE_PATH = Path(__file__).resolve().parents[1] / "turnstone/shared_static/voice_loop.js"
_MODULE = demodulize(_MODULE_PATH)

# `calls` is the ordered log every callback appends to, so a test can assert
# both what happened and what happened first.  `loop` is rebuilt per test by
# makeLoop(); the harness forwards each option to a recorder.
_PRELUDE = """
const calls = [];
const loop = createVoiceLoop({
  startListening: () => calls.push("start"),
  stopListening: () => calls.push("stop"),
  send: (text) => calls.push(["send", text]),
  setStatus: (state) => calls.push(["status", state]),
});
const state = () => loop.state;
"""


def _run(body: str) -> Any:
    src = (
        _MODULE
        + _PRELUDE
        + "\n(async () => {\n"
        + body
        + "\n})().catch((e) => { console.error(e); process.exit(1); });"
    )
    r = run_node_source(src)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_enable_starts_listening_and_disable_stops_everything() -> None:
    out = _run(
        """
loop.enable();
const on = state();
loop.disable();
const off = state();
loop.onBusy(true);            // nothing fires after a disable
loop.onTranscript("late");
console.log(JSON.stringify({ on, off, calls, after: state() }));
"""
    )
    assert out["on"] == "listening" and out["off"] == "off"
    assert out["calls"] == [
        ["status", "listening"],
        "start",
        "stop",
        ["status", "off"],
    ]
    assert out["after"] == "off"


def test_enable_is_idempotent_and_never_starts_a_second_recording() -> None:
    out = _run(
        """
loop.enable();
loop.enable();
loop.disable();
loop.disable();
console.log(JSON.stringify({ calls }));
"""
    )
    assert out["calls"] == [["status", "listening"], "start", "stop", ["status", "off"]]


def test_a_transcript_is_sent_once_and_moves_to_thinking() -> None:
    out = _run(
        """
loop.enable();
const micAllowed = loop.state === "listening";
loop.onTranscript("  what needs my attention?  ");
const sent = state();
loop.onTranscript("a second clip");     // ignored: the turn already started
console.log(JSON.stringify({ micAllowed, sent, calls, after: state() }));
"""
    )
    assert out["micAllowed"] is True
    assert out["sent"] == "thinking"
    assert out["after"] == "thinking"
    assert ["send", "what needs my attention?"] in out["calls"]
    assert ["send", "a second clip"] not in out["calls"]
    assert out["calls"].count(["status", "thinking"]) == 1


def test_an_empty_transcript_reopens_the_mic_instead_of_sending() -> None:
    out = _run(
        """
loop.enable();
loop.onTranscript("   ");
console.log(JSON.stringify({ calls, state: state() }));
"""
    )
    assert out["calls"] == [["status", "listening"], "start", ["status", "listening"], "start"]
    assert out["state"] == "listening"
    assert not [c for c in out["calls"] if isinstance(c, list) and c[0] == "send"]


def test_the_reply_speaking_then_finishing_returns_to_listening() -> None:
    out = _run(
        """
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
loop.onReplyStarted();
const speaking = state();
loop.onPlaybackDone({ reason: "finished", heard: ["hello"] });
const whileBusy = state();               // busy is still on: wait for it
loop.onBusy(false);
console.log(JSON.stringify({ speaking, whileBusy, state: state(), calls }));
"""
    )
    assert out["speaking"] == "speaking"
    assert out["whileBusy"] == "speaking"
    assert out["state"] == "listening"
    # The mic was opened exactly twice: the initial enable and the turn end.
    assert out["calls"].count("start") == 2
    assert out["calls"].count("stop") == 1


def test_idle_before_done_keeps_the_mic_closed_until_the_audio_ends() -> None:
    out = _run(
        """
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
loop.onReplyStarted();
loop.onBusy(false);                     // server turn is over...
const before = state();                 // ...but the reply is still speaking
loop.onPlaybackDone({ reason: "finished", heard: ["hello"] });
const after = state();
console.log(JSON.stringify({ before, after, starts: calls.filter((c) => c === "start").length }));
"""
    )
    assert out == {"before": "speaking", "after": "listening", "starts": 2}


def test_done_before_idle_keeps_the_mic_closed_until_the_turn_settles() -> None:
    out = _run(
        """
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
loop.onReplyStarted();
loop.onPlaybackDone({ reason: "finished", heard: ["hello"] });
const before = state();
loop.onBusy(false);
const after = state();
console.log(JSON.stringify({ before, after, starts: calls.filter((c) => c === "start").length }));
"""
    )
    assert out == {"before": "speaking", "after": "listening", "starts": 2}


def test_a_reply_with_nothing_spoken_returns_to_listening() -> None:
    out = _run(
        """
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
loop.onReplyStarted();
loop.onPlaybackDone({ reason: "finished", heard: [] });
loop.onBusy(false);
console.log(JSON.stringify({ state: state() }));
"""
    )
    assert out["state"] == "listening"


def test_a_turn_that_never_speaks_returns_to_listening_on_the_idle_edge() -> None:
    """A tool-only reply starts no run; no done will ever arrive."""
    out = _run(
        """
loop.enable();
loop.onTranscript("run the tests");
loop.onBusy(true);
loop.onBusy(false);
console.log(JSON.stringify({ state: state(), starts: calls.filter((c) => c === "start").length }));
"""
    )
    assert out == {"state": "listening", "starts": 2}


def test_a_cancelled_playback_or_an_error_returns_to_listening_not_off() -> None:
    for reason in ("cancelled", "error"):
        out = _run(
            f"""
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
loop.onReplyStarted();
loop.onPlaybackDone({{ reason: "{reason}", heard: [] }});
loop.onBusy(false);
console.log(JSON.stringify({{ state: state() }}));
"""
        )
        assert out["state"] == "listening", reason


def test_a_busy_edge_while_transcribing_abandons_the_clip() -> None:
    """Another tab's turn starting mid-upload must not let the transcript
    queue itself behind that turn."""
    out = _run(
        """
loop.enable();
loop.onMicState("transcribing");
loop.onBusy(true);
const during = state();
loop.onTranscript("a stale clip");      // ignored: the turn is no longer ours
console.log(JSON.stringify({ during, state: state(), sends: calls.filter((c) => Array.isArray(c) && c[0] === "send") }));
"""
    )
    assert out == {"during": "thinking", "state": "thinking", "sends": []}


def test_a_transcript_while_speaking_is_ignored_and_never_queued() -> None:
    out = _run(
        """
loop.enable();
loop.onTranscript("first");
loop.onBusy(true);
loop.onReplyStarted();
loop.onTranscript("a late clip");       // the mic should not be open; drop it
loop.onPlaybackDone({ reason: "finished", heard: ["first"] });
loop.onBusy(false);
console.log(JSON.stringify({ state: state(), sends: calls.filter((c) => Array.isArray(c) && c[0] === "send") }));
"""
    )
    assert out["state"] == "listening"
    assert out["sends"] == [["send", "first"]]


def test_disable_mid_speak_stops_the_mic_and_ignores_the_late_done() -> None:
    out = _run(
        """
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
loop.onReplyStarted();
loop.disable();
loop.onPlaybackDone({ reason: "finished", heard: ["hello"] });
loop.onBusy(false);
console.log(JSON.stringify({ state: state(), calls }));
"""
    )
    assert out["state"] == "off"
    # disable stops the mic; the late done/busy callbacks add nothing.
    assert out["calls"] == [
        ["status", "listening"],
        "start",
        "stop",  # the clip stops before the turn moves on
        ["status", "thinking"],
        ["send", "hello"],
        ["status", "speaking"],
        "stop",  # disable releases anything still live
        ["status", "off"],
    ]


def test_a_typed_turn_while_listening_closes_the_mic_and_reopens_after() -> None:
    """A turn this loop did not start must still keep the mic shut while it
    runs — that is the half-duplex guarantee — and give it back after."""
    out = _run(
        """
loop.enable();
loop.onBusy(true);                      // send button pressed, not the mic
const during = state();
loop.onBusy(false);
console.log(JSON.stringify({ during, state: state(), starts: calls.filter((c) => c === "start").length }));
"""
    )
    assert out == {"during": "thinking", "state": "listening", "starts": 2}


def test_the_mic_transcribing_state_is_reported_and_recovers_on_a_discard() -> None:
    out = _run(
        """
loop.enable();
loop.onMicState("transcribing");
const transcribing = state();
loop.onMicState("idle");                 // discarded / failed clip: no transcript
console.log(JSON.stringify({ transcribing, state: state(), calls }));
"""
    )
    assert out["transcribing"] == "transcribing"
    assert out["state"] == "listening"
    assert ["status", "transcribing"] in out["calls"]


def test_a_successful_transcript_wins_over_the_trailing_mic_idle() -> None:
    out = _run(
        """
loop.enable();
loop.onMicState("recording");
loop.onMicState("transcribing");
loop.onTranscript("hello");
loop.onMicState("idle");                 // the mic always reports idle after upload
console.log(JSON.stringify({ state: state() }));
"""
    )
    assert out["state"] == "thinking"


def test_a_recording_that_ends_with_nothing_to_upload_reopens_the_mic() -> None:
    """An empty clip goes recording -> idle with no upload, so neither a
    transcript nor `transcribing` ever arrives.  The loop used to stay in
    listening with the mic closed; that edge now opens it again, once."""
    out = _run(
        """
const starts = () => calls.filter((c) => c === "start").length;
loop.enable();                            // start 1
loop.onMicState("recording");
loop.onMicState("idle");                  // the clip was empty: nothing uploaded
const reopened = [starts(), state()];
loop.onMicState("idle");                  // a repeated idle is not another clip
console.log(JSON.stringify({ reopened, repeated: starts() }));
"""
    )
    assert out == {"reopened": [2, "listening"], "repeated": 2}


def test_only_a_recording_that_ended_is_restarted() -> None:
    """The restart is for a mic that recorded and then closed.  A start that
    never recorded (a microphone that cannot open reports idle again) is not
    retried, or it would spin, and a clip that went up is the transcript's
    business."""
    out = _run(
        """
const starts = () => calls.filter((c) => c === "start").length;
loop.enable();
loop.onMicState("idle");                  // never recorded
const neverRecorded = starts();
loop.onMicState("recording");
loop.onMicState("transcribing");
loop.onTranscript("hello");               // thinking
loop.onMicState("idle");
const uploaded = [starts(), state()];
console.log(JSON.stringify({ neverRecorded, uploaded }));
"""
    )
    assert out == {"neverRecorded": 1, "uploaded": [1, "thinking"]}


def test_a_second_empty_recording_in_a_row_is_not_restarted() -> None:
    """One empty clip is restarted.  A recording that ends empty again, with
    no clip in between, is a microphone that keeps dying: restarting that
    would open and close it for as long as voice mode is on.  A clip that
    goes up, like every other listening entry, allows the next restart."""
    out = _run(
        """
const starts = () => calls.filter((c) => c === "start").length;
loop.enable();                            // start 1
loop.onMicState("recording");
loop.onMicState("idle");                  // empty: start 2
loop.onMicState("recording");
loop.onMicState("idle");                  // empty again: left closed
const second = [starts(), state()];
loop.onMicState("recording");             // the mic is opened by hand
loop.onMicState("transcribing");
loop.onMicState("idle");                  // the upload failed: start 3
loop.onMicState("recording");
loop.onMicState("idle");                  // the first empty one since a clip: start 4
console.log(JSON.stringify({ second, afterClip: starts() }));
"""
    )
    assert out == {"second": [2, "listening"], "afterClip": 4}


def test_every_transition_tells_the_status_line() -> None:
    out = _run(
        """
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
loop.onReplyStarted();
loop.onPlaybackDone({ reason: "finished", heard: ["hello"] });
loop.onBusy(false);
loop.disable();
console.log(JSON.stringify(calls.filter((c) => Array.isArray(c) && c[0] === "status").map((c) => c[1])));
"""
    )
    assert out == [
        "listening",
        "thinking",
        "speaking",
        "listening",
        "off",
    ]


def test_a_listening_entry_while_busy_defers_the_mic_to_the_idle_edge() -> None:
    """A session reopened mid-turn lands in listening with a closed mic; the
    idle edge opens it, exactly once."""
    out = _run(
        """
let refuse = true;                      // the coordinator is mid-turn
const deferred = createVoiceLoop({
  startListening: () => (refuse ? false : calls.push("start")),
  stopListening: () => calls.push("stop"),
  send: (text) => calls.push(["send", text]),
  setStatus: (state) => calls.push(["status", state]),
});
deferred.enable();                      // listens, but the mic refuses
const opened = calls.filter((c) => c === "start").length;
deferred.onBusy(true);
refuse = false;
deferred.onBusy(false);                 // the idle edge fulfils the entry
const afterIdle = calls.filter((c) => c === "start").length;
deferred.onBusy(false);                 // no busy edge, no second start
const afterRepeat = calls.filter((c) => c === "start").length;
console.log(JSON.stringify({ opened, afterIdle, afterRepeat, state: deferred.state }));
"""
    )
    assert out == {"opened": 0, "afterIdle": 1, "afterRepeat": 1, "state": "listening"}


# --- mic mute: voice mode stays on, the mic stays shut -----------------------


def test_muting_while_listening_closes_the_mic_and_keeps_voice_mode() -> None:
    out = _run(
        """
loop.enable();
calls.length = 0;
loop.setMuted(true);
console.log(JSON.stringify({ calls, state: state(), muted: loop.muted }));
"""
    )
    assert out["calls"] == ["stop", ["status", "muted"]]
    assert out["state"] == "listening"
    assert out["muted"] is True


def test_a_muted_turn_still_plays_and_then_does_not_reopen_the_mic() -> None:
    """The reason to mute: a reply (a worker's report) still plays, but the
    mic stays shut afterwards so a side conversation is not sent."""
    out = _run(
        """
loop.enable();
loop.setMuted(true);
loop.onBusy(true);                 // a notification turn starts
loop.onReplyStarted();
const mid = state();
loop.onPlaybackDone({ reason: "finished", heard: ["x"] });
calls.length = 0;
loop.onBusy(false);
console.log(JSON.stringify({ mid, calls, state: state() }));
"""
    )
    assert out["mid"] == "speaking"
    assert "start" not in out["calls"]
    assert out["calls"] == [["status", "muted"]]
    assert out["state"] == "listening"


def test_unmuting_while_listening_opens_the_mic() -> None:
    out = _run(
        """
loop.enable();
loop.setMuted(true);
calls.length = 0;
loop.setMuted(false);
console.log(JSON.stringify({ calls, muted: loop.muted }));
"""
    )
    assert out["calls"] == [["status", "listening"], "start"]
    assert out["muted"] is False


def test_an_unmute_that_beats_the_recorders_stop_still_reopens_the_mic() -> None:
    """Muting stops the recorder, and its stop event lands a moment later.  An
    unmute inside that moment asks for the mic while the old recording is
    still closing, and the mic controller ignores a start then.  The stop
    event's idle report is what opens the mic, so the loop is not left in
    listening with nothing recording."""
    out = _run(
        """
const starts = () => calls.filter((c) => c === "start").length;
loop.enable();                            // start 1
loop.onMicState("recording");
loop.setMuted(true);                      // the recorder is told to stop
loop.setMuted(false);                     // start 2: ignored by a mic still recording
const early = starts();
loop.onMicState("idle");                  // the muted clip's stop event
console.log(JSON.stringify({ early, late: [starts(), state(), loop.muted] }));
"""
    )
    assert out == {"early": 2, "late": [3, "listening", False]}


def test_muting_mid_turn_only_takes_effect_when_the_turn_ends() -> None:
    out = _run(
        """
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
calls.length = 0;
loop.setMuted(true);               // no mic to close, status stays "thinking"
const mid = calls.slice();
loop.onBusy(false);                // no reply run: turn over
console.log(JSON.stringify({ mid, calls, state: state() }));
"""
    )
    assert out["mid"] == []
    assert "start" not in out["calls"]
    assert out["state"] == "listening"


def test_unmuting_mid_turn_reopens_the_mic_on_the_normal_edge() -> None:
    out = _run(
        """
loop.enable();
loop.setMuted(true);
loop.onBusy(true);
loop.setMuted(false);
calls.length = 0;
loop.onBusy(false);
console.log(JSON.stringify({ calls }));
"""
    )
    assert out["calls"] == [["status", "listening"], "start"]


def test_a_transcript_arriving_after_mute_is_dropped() -> None:
    """A clip already uploading when the user muted must not be sent."""
    out = _run(
        """
loop.enable();
loop.onMicState("transcribing");
loop.setMuted(true);
calls.length = 0;
loop.onTranscript("talking to someone else");
console.log(JSON.stringify({ calls, state: state() }));
"""
    )
    assert out["calls"] == []
    assert out["state"] == "listening"


def test_disable_clears_mute_so_the_next_session_listens() -> None:
    out = _run(
        """
loop.enable();
loop.setMuted(true);
loop.disable();
calls.length = 0;
loop.enable();
console.log(JSON.stringify({ calls, muted: loop.muted }));
"""
    )
    assert out["muted"] is False
    assert out["calls"] == [["status", "listening"], "start"]


def test_mute_while_off_is_ignored() -> None:
    out = _run(
        """
loop.setMuted(true);
console.log(JSON.stringify({ calls, muted: loop.muted }));
"""
    )
    assert out["calls"] == []
    assert out["muted"] is False


# A turn can speak more than once: text, a tool call, more text.  Each segment
# is its own speech run, so these cover whose end the loop believes.
_STARTS = 'const starts = () => calls.filter((c) => c === "start").length;'


def test_a_second_spoken_segment_keeps_the_mic_closed_until_it_ends() -> None:
    """The first segment's end arrives while the turn is still running.  It
    must not stand in for the second segment's: the mic stays shut until the
    audio playing now has ended."""
    out = _run(
        _STARTS
        + """
loop.enable();
loop.onTranscript("hi");
loop.onBusy(true);
const first = {}, second = {};
loop.onReplyStarted(first);
loop.onPlaybackDone({ reason: "finished", heard: ["a"] }, first);
loop.onReplyStarted(second);                    // more speech after a tool call
loop.onBusy(false);                             // the turn settles mid-speech
const mid = { state: state(), starts: starts() };
loop.onPlaybackDone({ reason: "finished", heard: ["b"] }, second);
const statuses = calls.filter((c) => Array.isArray(c) && c[0] === "status").map((c) => c[1]);
console.log(JSON.stringify({ mid, end: state(), starts: starts(), statuses }));
"""
    )
    assert out["mid"] == {"state": "speaking", "starts": 1}
    assert out["end"] == "listening" and out["starts"] == 2
    # One `speaking` for the whole turn: a second segment is not a new state.
    assert out["statuses"] == ["listening", "thinking", "speaking", "listening"]


def test_the_late_end_of_a_replaced_run_does_not_reopen_the_mic() -> None:
    """A new segment replaces a run that is still speaking, and the replaced
    run reports `cancelled` a moment after the new one started."""
    out = _run(
        _STARTS
        + """
loop.enable();
loop.onTranscript("hi");
loop.onBusy(true);
const first = {}, second = {};
loop.onReplyStarted(first);
loop.onReplyStarted(second);
loop.onPlaybackDone({ reason: "cancelled", heard: [] }, first);
loop.onBusy(false);
const mid = { state: state(), starts: starts() };
loop.onPlaybackDone({ reason: "finished", heard: ["b"] }, second);
console.log(JSON.stringify({ mid, end: state(), starts: starts() }));
"""
    )
    assert out["mid"] == {"state": "speaking", "starts": 1}
    assert out["end"] == "listening" and out["starts"] == 2


def test_an_end_that_names_no_run_counts_for_the_current_one() -> None:
    """The pane reports a refused send and an unplayable reply without a run
    to name.  Those still end the wait."""
    out = _run(
        """
loop.enable();
loop.onTranscript("hi");
loop.onBusy(true);
loop.onReplyStarted({});
loop.onPlaybackDone({ reason: "cancelled", heard: [] });
loop.onBusy(false);
console.log(JSON.stringify({ end: state() }));
"""
    )
    assert out["end"] == "listening"


def test_a_named_end_is_believed_when_the_turn_named_no_run() -> None:
    """A pane that does not name its runs must not strand the loop: with no
    run to compare against, any end is the turn's."""
    out = _run(
        """
loop.enable();
loop.onTranscript("hi");
loop.onBusy(true);
loop.onReplyStarted();
loop.onPlaybackDone({ reason: "finished", heard: ["a"] }, {});
loop.onBusy(false);
console.log(JSON.stringify({ end: state() }));
"""
    )
    assert out["end"] == "listening"


# ---------------------------------------------------------------------------
# A speaker press inside the mode
# ---------------------------------------------------------------------------


def test_a_speaker_press_while_listening_closes_the_mic_until_it_ends() -> None:
    """The loop did not start this playback, but an open mic would hear it and
    the read-aloud would be sent as a turn."""
    out = _run(
        """
loop.enable();
const run = {};
loop.onManualPlayback(run);
const during = { state: state(), stops: calls.filter((c) => c === "stop").length };
loop.onPlaybackDone({ reason: "finished", heard: ["an earlier reply"] }, run);
console.log(JSON.stringify({ during, state: state(), calls }));
"""
    )
    assert out["during"] == {"state": "speaking", "stops": 1}
    assert out["state"] == "listening"
    assert out["calls"] == [
        ["status", "listening"],
        "start",
        "stop",
        ["status", "speaking"],
        ["status", "listening"],
        "start",
    ]


def test_a_clip_in_flight_is_dropped_by_a_speaker_press() -> None:
    out = _run(
        """
loop.enable();
loop.onMicState("recording");
loop.onMicState("transcribing");
const run = {};
loop.onManualPlayback(run);
loop.onTranscript("the clip that was uploading");
loop.onMicState("idle");                 // the abandoned upload settles
const during = state();
loop.onPlaybackDone({ reason: "cancelled", heard: [] }, run);   // pressed again to stop
console.log(JSON.stringify({ during, state: state(), calls }));
"""
    )
    assert out["during"] == "speaking"
    assert out["state"] == "listening"
    assert not [c for c in out["calls"] if isinstance(c, list) and c[0] == "send"]
    assert out["calls"].count("stop") == 1


def test_a_speaker_press_during_a_spoken_reply_takes_the_turn_over() -> None:
    """The press replaces the reply being read.  The replaced run reports
    `cancelled`, which must not reopen the mic under the new playback."""
    out = _run(
        """
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
const reply = {}, manual = {};
loop.onReplyStarted(reply);
loop.onBusy(false);
loop.onManualPlayback(manual);
loop.onPlaybackDone({ reason: "cancelled", heard: ["the"] }, reply);
const afterReplaced = { state: state(), starts: calls.filter((c) => c === "start").length };
loop.onPlaybackDone({ reason: "finished", heard: ["an earlier reply"] }, manual);
console.log(JSON.stringify({ afterReplaced, state: state(), starts: calls.filter((c) => c === "start").length }));
"""
    )
    assert out["afterReplaced"] == {"state": "speaking", "starts": 1}
    assert out["state"] == "listening"
    assert out["starts"] == 2


def test_a_speaker_press_while_thinking_is_waited_for_at_the_idle_edge() -> None:
    """A turn that says nothing ends on the idle edge alone.  With a read-aloud
    the user started still playing, that edge must not open the mic."""
    out = _run(
        """
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
const manual = {};
loop.onManualPlayback(manual);
loop.onBusy(false);                      // a tool-only turn: no reply run
const atIdle = { state: state(), starts: calls.filter((c) => c === "start").length };
loop.onPlaybackDone({ reason: "finished", heard: ["x"] }, manual);
console.log(JSON.stringify({ atIdle, state: state() }));
"""
    )
    assert out["atIdle"] == {"state": "speaking", "starts": 1}
    assert out["state"] == "listening"


def test_the_turns_own_reply_takes_over_from_a_speaker_press() -> None:
    out = _run(
        """
loop.enable();
loop.onTranscript("hello");
loop.onBusy(true);
const manual = {}, reply = {};
loop.onManualPlayback(manual);
loop.onReplyStarted(reply);              // the reply starts and replaces the read-aloud
loop.onPlaybackDone({ reason: "cancelled", heard: [] }, manual);
loop.onBusy(false);
const waiting = state();
loop.onPlaybackDone({ reason: "finished", heard: ["hi"] }, reply);
console.log(JSON.stringify({ waiting, state: state() }));
"""
    )
    assert out["waiting"] == "speaking"
    assert out["state"] == "listening"


def test_a_speaker_press_with_the_mode_off_is_not_the_loops() -> None:
    out = _run(
        """
loop.onManualPlayback({});
console.log(JSON.stringify({ state: state(), calls }));
"""
    )
    assert out == {"state": "off", "calls": []}


# ---------------------------------------------------------------------------
# One Voice mode per page
# ---------------------------------------------------------------------------


def test_claiming_voice_mode_takes_it_from_the_pane_that_had_it() -> None:
    """Two panes listening at once would both record one sentence and both
    send it, so a page has one holder and the newest claim wins."""
    out = _run(
        """
const log = [];
const releaseA = claimVoiceMode(() => log.push("A off"));
const first = log.slice();                                   // nobody to stop
const releaseB = claimVoiceMode(() => log.push("B off"));    // A is told to stop
const second = log.slice();
releaseA();                              // A's late release must not free B's claim
const releaseC = claimVoiceMode(() => log.push("C off"));    // so B is still told
const third = log.slice();
releaseC();                              // C turned the mode off itself
releaseC();                              // twice is harmless
claimVoiceMode(() => log.push("D off"));                     // nobody holds it now
console.log(JSON.stringify({ first, second, third, last: log }));
"""
    )
    assert out["first"] == []
    assert out["second"] == ["A off"]
    assert out["third"] == ["A off", "B off"]
    assert out["last"] == ["A off", "B off"]


def test_a_holder_that_cannot_be_stopped_does_not_block_the_next_claim() -> None:
    out = _run(
        """
const log = [];
claimVoiceMode(() => { throw new Error("a pane that is already gone"); });
let threw = false;
try { claimVoiceMode(() => log.push("B off")); } catch (_e) { threw = true; }
claimVoiceMode(() => log.push("C off"));
console.log(JSON.stringify({ threw, log }));
"""
    )
    assert out == {"threw": False, "log": ["B off"]}


# ---------------------------------------------------------------------------
# A mic the loop never opened
# ---------------------------------------------------------------------------


def test_closing_a_mic_the_loop_never_opened_stops_nothing() -> None:
    """Voice mode turned on mid-turn: the mic refused the start, so the loop
    has no clip of its own to discard.  Stopping anyway reached a dictation
    still uploading from before the mode came on, and threw it away."""
    out = _run(
        """
const stops = () => calls.filter((c) => c === "stop").length;
const refused = () => createVoiceLoop({
  startListening: () => false,            // the coordinator is mid-turn
  stopListening: () => calls.push("stop"),
  send: (text) => calls.push(["send", text]),
  setStatus: (state) => calls.push(["status", state]),
});
const turn = refused();
turn.enable();
turn.onBusy(true);
const busyEdge = { state: turn.state, stops: stops() };
const press = refused();
press.enable();
press.onManualPlayback({});
console.log(JSON.stringify({ busyEdge, press: { state: press.state, stops: stops() } }));
"""
    )
    assert out["busyEdge"] == {"state": "thinking", "stops": 0}
    assert out["press"] == {"state": "speaking", "stops": 0}


def test_a_deferred_mic_that_did_open_is_closed_again() -> None:
    """The refusal is forgotten once the idle edge has opened the mic: the
    next turn closes it as usual."""
    out = _run(
        """
let refuse = true;
const deferred = createVoiceLoop({
  startListening: () => (refuse ? false : calls.push("start")),
  stopListening: () => calls.push("stop"),
  send: (text) => calls.push(["send", text]),
  setStatus: (state) => calls.push(["status", state]),
});
deferred.enable();
deferred.onBusy(true);
refuse = false;
deferred.onBusy(false);                 // the idle edge opens the mic
deferred.onBusy(true);                  // a typed turn: the open mic closes
console.log(JSON.stringify(calls.filter((c) => c === "start" || c === "stop")));
"""
    )
    assert out == ["start", "stop"]


# ---------------------------------------------------------------------------
# Audio another session on the page plays
# ---------------------------------------------------------------------------
# It holds the mic shut without touching the turn: the loop keeps waiting on
# its own reply, and the hold has its own edge to open the mic on.

_STARTS = 'const starts = () => calls.filter((c) => c === "start").length;'


def test_the_mic_is_closed_before_the_state_moves_on() -> None:
    """The pane drops an upload only while the loop still says `transcribing`:
    that is how it tells a clip of the loop's from a dictation made before the
    mode came on.  So no way out may change the state first."""
    out = _run(
        """
const ways = {
  off: (l) => l.disable(),
  typed: (l) => l.onBusy(true),
  speaker: (l) => l.onManualPlayback({}),
  other: (l) => l.onOtherPlayback({}),
  muted: (l) => l.setMuted(true),
  sent: (l) => l.onTranscript("hello"),
};
const seen = {};
for (const [name, leave] of Object.entries(ways)) {
  seen[name] = [];
  const l = createVoiceLoop({ stopListening: () => seen[name].push(l.state) });
  l.enable();
  l.onMicState("recording");
  l.onMicState("transcribing");
  leave(l);
}
console.log(JSON.stringify(seen));
"""
    )
    ways = ("off", "typed", "speaker", "other", "muted", "sent")
    assert out == {name: ["transcribing"] for name in ways}


def test_other_audio_while_listening_closes_the_mic_and_waits() -> None:
    out = _run(
        """
loop.enable();
const other = {};
loop.onOtherPlayback(other);
const during = { state: state(), held: loop.held };
loop.onOtherPlaybackDone(other);
console.log(JSON.stringify({ during, held: loop.held, calls }));
"""
    )
    assert out["during"] == {"state": "listening", "held": True}
    assert out["held"] is False
    assert out["calls"] == [
        ["status", "listening"],
        "start",
        "stop",
        ["status", "waiting"],
        ["status", "listening"],
        "start",
    ]


def test_other_audio_does_not_take_the_turns_reply() -> None:
    """The reply's run exists before its first clip.  A speaker pressed in
    another session in that window was taken for the turn's speech; the reply
    then stopped it, its end finished the turn, and the mic opened under the
    reply."""
    out = _run(
        _STARTS
        + """
loop.enable();
loop.onTranscript("a question");
loop.onBusy(true);
const reply = {}, other = {};
loop.onReplyStarted(reply);                     // created; nothing spoken yet
loop.onOtherPlayback(other);
loop.onOtherPlaybackDone(other);                // the reply's first clip stopped it
loop.onBusy(false);                             // the turn settles; the reply is still read
const mid = { state: state(), starts: starts() };
loop.onPlaybackDone({ reason: "finished", heard: ["the reply"] }, reply);
console.log(JSON.stringify({ mid, state: state(), starts: starts() }));
"""
    )
    assert out["mid"] == {"state": "speaking", "starts": 1}
    assert out["state"] == "listening" and out["starts"] == 2


def test_a_turn_that_ends_under_other_audio_waits_for_that_audio() -> None:
    """The turn was stopped while another session's read-aloud played on.  The
    mic was refused for that audio and nothing opened it afterwards."""
    out = _run(
        _STARTS
        + """
loop.enable();
loop.onTranscript("a question");
loop.onBusy(true);
const reply = {}, other = {};
loop.onOtherPlayback(other);
loop.onReplyStarted(reply);
loop.onPlaybackDone({ reason: "cancelled", heard: [] }, reply);
loop.onBusy(false);
const mid = { state: state(), held: loop.held, starts: starts(), status: calls[calls.length - 1] };
loop.onOtherPlaybackDone(other);
console.log(JSON.stringify({ mid, starts: starts(), status: calls[calls.length - 2] }));
"""
    )
    assert out["mid"] == {
        "state": "listening",
        "held": True,
        "starts": 1,
        "status": ["status", "waiting"],
    }
    assert out["starts"] == 2 and out["status"] == ["status", "listening"]


def test_other_audio_that_was_replaced_ends_late_without_opening_the_mic() -> None:
    out = _run(
        _STARTS
        + """
loop.enable();
const first = {}, second = {};
loop.onOtherPlayback(first);
loop.onOtherPlayback(second);
loop.onOtherPlaybackDone(first);                // replaced; it reports its end late
const mid = { held: loop.held, starts: starts() };
loop.onOtherPlaybackDone(second);
console.log(JSON.stringify({ mid, held: loop.held, starts: starts(),
  stops: calls.filter((c) => c === "stop").length }));
"""
    )
    assert out["mid"] == {"held": True, "starts": 1}
    assert out["held"] is False and out["starts"] == 2
    # The mic was open once, so it was closed once.
    assert out["stops"] == 1


def test_an_idle_edge_does_not_open_the_mic_under_other_audio() -> None:
    out = _run(
        _STARTS
        + """
loop.enable();
const other = {};
loop.onOtherPlayback(other);
loop.onBusy(false);
const idle = starts();
loop.onOtherPlaybackDone(other);
console.log(JSON.stringify({ idle, after: starts() }));
"""
    )
    assert out == {"idle": 1, "after": 2}


def test_a_transcript_that_arrives_under_other_audio_is_dropped() -> None:
    """The mic is shut, so this can only be the clip that was abandoned when
    the audio started."""
    out = _run(
        """
loop.enable();
loop.onOtherPlayback({});
loop.onTranscript("heard before the press");
console.log(JSON.stringify({ state: state(), sent: calls.filter((c) => Array.isArray(c) && c[0] === "send") }));
"""
    )
    assert out == {"state": "listening", "sent": []}


def test_the_mic_closing_for_other_audio_does_not_reopen_it() -> None:
    """The stopped recording reports idle with nothing uploaded, which is the
    edge that restarts an empty clip."""
    out = _run(
        _STARTS
        + """
loop.enable();
loop.onMicState("recording");
const other = {};
loop.onOtherPlayback(other);
loop.onMicState("idle");
const held = starts();
loop.onOtherPlaybackDone(other);
const opened = starts();
loop.onMicState("recording");
loop.onMicState("idle");                        // and an empty clip is restarted as before
console.log(JSON.stringify({ held, opened, restarted: starts() }));
"""
    )
    assert out == {"held": 1, "opened": 2, "restarted": 3}


def test_turning_the_mode_off_forgets_other_audio() -> None:
    out = _run(
        _STARTS
        + """
const early = {};
loop.onOtherPlayback(early);                    // before the mode is on: not the loop's concern
loop.enable();
const first = { held: loop.held, starts: starts() };
const other = {};
loop.onOtherPlayback(other);
loop.disable();
loop.enable();
const again = { held: loop.held, starts: starts() };
loop.onOtherPlaybackDone(other);                // the old run ends late
console.log(JSON.stringify({ first, again, starts: starts() }));
"""
    )
    assert out["first"] == {"held": False, "starts": 1}
    assert out["again"] == {"held": False, "starts": 2}
    assert out["starts"] == 2


# The mic switch and another session's audio
# ---------------------------------------------------------------------------


def test_other_audio_ending_does_not_open_a_muted_mic() -> None:
    out = _run(
        _STARTS
        + """
loop.enable();
loop.setMuted(true);
const other = {};
loop.onOtherPlayback(other);
loop.onOtherPlaybackDone(other);
console.log(JSON.stringify({ starts: starts(), muted: loop.muted, status: calls[calls.length - 1] }));
"""
    )
    assert out == {"starts": 1, "muted": True, "status": ["status", "muted"]}


def test_unmuting_under_other_audio_waits_for_that_audio() -> None:
    out = _run(
        _STARTS
        + """
loop.enable();
const other = {};
loop.onOtherPlayback(other);
loop.setMuted(true);
loop.setMuted(false);
const mid = { starts: starts(), status: calls[calls.length - 1] };
loop.onOtherPlaybackDone(other);
console.log(JSON.stringify({ mid, starts: starts() }));
"""
    )
    assert out["mid"] == {"starts": 1, "status": ["status", "waiting"]}
    assert out["starts"] == 2


# ---------------------------------------------------------------------------
# Someone dictates in another session on the page
# ---------------------------------------------------------------------------
# Two open microphones record the same sentence, and the listening loop would
# send its copy as a turn.  Its mic stays shut while the other one is open.


def test_another_sessions_microphone_closes_this_one_until_it_is_shut() -> None:
    out = _run(
        """
loop.enable();
loop.onOtherMic(true);
const during = { state: state(), held: loop.held };
loop.onOtherMic(true);                          // told again: nothing has changed
loop.onOtherMic(false);
const after = loop.held;
loop.onOtherMic(false);
console.log(JSON.stringify({ during, after, calls }));
"""
    )
    assert out["during"] == {"state": "listening", "held": True}
    assert out["after"] is False
    assert out["calls"] == [
        ["status", "listening"],
        "start",
        "stop",
        ["status", "waiting-mic"],
        ["status", "listening"],
        "start",
    ]


def test_a_sentence_that_was_finished_before_is_still_sent() -> None:
    """Its recording had ended when the other microphone opened, so it was
    spoken to this session and nothing of it is in the other one."""
    out = _run(
        """
loop.enable();
loop.onMicState("recording");
loop.onMicState("transcribing");
loop.onOtherMic(true);
const mid = { state: state(), stops: calls.filter((c) => c === "stop").length };
loop.onTranscript("what is new");
console.log(JSON.stringify({ mid, state: state(), sent: calls.filter((c) => c[0] === "send") }));
"""
    )
    assert out["mid"] == {"state": "transcribing", "stops": 0}
    assert out["state"] == "thinking" and out["sent"] == [["send", "what is new"]]


# A loop whose pane can hand over the clip being recorded: `heard` is whether there is
# speech in it.
_HEARS = """
let heard = true;
const hears = createVoiceLoop({
  startListening: () => calls.push("start"),
  stopListening: () => calls.push("stop"),
  finishListening: () => { calls.push("finish"); return heard; },
  send: (text) => calls.push(["send", text]),
  setStatus: (state) => calls.push(["status", state]),
});
hears.enable();
hears.onMicState("recording");
calls.length = 0;
"""


def test_a_sentence_just_spoken_is_handed_over_when_another_microphone_opens() -> None:
    """Its pause has not run out, so the clip is still being recorded.  Dropping it lost
    what was said without a word, and with a long pause that is an easy thing to do."""
    out = _run(
        _HEARS
        + """
hears.onOtherMic(true);
const closing = { state: hears.state, calls: calls.splice(0) };
hears.onMicState("transcribing");
hears.onTranscript("what is new");
hears.onMicState("idle");
hears.onBusy(true);
hears.onBusy(false);                            // a turn with nothing to say
console.log(JSON.stringify({ closing, calls }));
"""
    )
    assert out["closing"] == {"state": "listening", "calls": ["finish"]}
    assert out["calls"] == [
        ["status", "transcribing"],
        "stop",
        ["status", "thinking"],
        ["send", "what is new"],
        ["status", "waiting-mic"],
    ]


def test_a_recording_with_nothing_said_in_it_is_dropped_for_another_microphone() -> None:
    out = _run(
        _HEARS
        + """
heard = false;
hears.onOtherMic(true);
console.log(JSON.stringify({ state: hears.state, calls }));
"""
    )
    assert out == {"state": "listening", "calls": ["finish", "stop", ["status", "waiting-mic"]]}


def test_a_clip_handed_over_that_turns_out_empty_waits_for_the_other_microphone() -> None:
    out = _run(
        _HEARS
        + """
hears.onOtherMic(true);
hears.onMicState("idle");
const held = calls.splice(0);
hears.onOtherMic(false);
console.log(JSON.stringify({ held, calls }));
"""
    )
    assert out == {
        "held": ["finish", ["status", "waiting-mic"]],
        "calls": [["status", "listening"], "start"],
    }


def test_an_empty_clip_waits_for_the_other_microphone_after_the_one_restart_too() -> None:
    """One restart keeps a dead microphone from being opened over and over.  Nothing is
    opened while the mic is held, but the line said "Listening" over a closed one."""
    out = _run(
        _HEARS
        + """
hears.onMicState("idle");                       // empty: the one restart
hears.onMicState("recording");
calls.length = 0;
hears.onOtherMic(true);
hears.onMicState("idle");                       // the clip handed over is empty too
const held = calls.splice(0);
hears.onOtherMic(false);
console.log(JSON.stringify({ held, calls }));
"""
    )
    assert out == {
        "held": ["finish", ["status", "waiting-mic"]],
        "calls": [["status", "listening"], "start"],
    }


def test_a_clip_handed_over_is_still_sent_when_the_other_microphone_shuts_at_once() -> None:
    out = _run(
        _HEARS
        + """
hears.onOtherMic(true);
hears.onOtherMic(false);                        // before the recorder has closed
const closing = calls.splice(0);
hears.onMicState("transcribing");
hears.onTranscript("what is new");
console.log(JSON.stringify({ closing, calls }));
"""
    )
    # A mic whose recorder is still closing ignores the start.
    assert out["closing"] == ["finish", ["status", "listening"], "start"]
    assert out["calls"] == [
        ["status", "transcribing"],
        "stop",
        ["status", "thinking"],
        ["send", "what is new"],
    ]


def test_a_dictation_the_loop_did_not_start_is_not_handed_over() -> None:
    """The mode came on while both sessions were being dictated into.  The mic was
    refused to the loop, and what is being recorded has the other one's words in it."""
    out = _run(
        _HEARS
        + """
const calls2 = [];
const refused = createVoiceLoop({
  startListening: () => false,
  stopListening: () => calls2.push("stop"),
  finishListening: () => { calls2.push("finish"); return true; },
  setStatus: (state) => calls2.push(["status", state]),
});
refused.enable();
refused.onOtherMic(true);
console.log(JSON.stringify(calls2));
"""
    )
    assert out == [["status", "listening"], ["status", "waiting-mic"]]


def test_a_clip_with_nothing_to_send_waits_for_the_other_microphone() -> None:
    """Nothing was heard in it, or its upload failed: the mic is due, but not
    while someone dictates elsewhere."""
    out = _run(
        _STARTS
        + """
const seen = [];
for (const end of [() => loop.onTranscript("  "), () => loop.onMicState("idle")]) {
  loop.enable();
  loop.onMicState("recording");
  loop.onMicState("transcribing");
  loop.onOtherMic(true);
  const before = starts();
  end();
  const held = { state: state(), opened: starts() - before, status: calls[calls.length - 1] };
  loop.onOtherMic(false);
  seen.push({ held, after: starts() - before });
  loop.disable();
}
console.log(JSON.stringify(seen));
"""
    )
    waits = {"state": "listening", "opened": 0, "status": ["status", "waiting-mic"]}
    assert out == [{"held": waits, "after": 1}, {"held": waits, "after": 1}]


def test_a_turn_is_not_touched_by_another_sessions_microphone() -> None:
    """The mic is shut mid-turn anyway.  The turn ends as usual, and only then
    does the loop wait for the other microphone."""
    out = _run(
        _STARTS
        + """
loop.enable();
loop.onTranscript("a question");
loop.onBusy(true);
const reply = {};
loop.onReplyStarted(reply);
const before = calls.length;
loop.onOtherMic(true);
const during = { state: state(), moved: calls.length - before };
loop.onBusy(false);
loop.onPlaybackDone({ reason: "finished", heard: ["the reply"] }, reply);
const over = { state: state(), starts: starts(), status: calls[calls.length - 1] };
loop.onOtherMic(false);
console.log(JSON.stringify({ during, over, starts: starts() }));
"""
    )
    assert out["during"] == {"state": "speaking", "moved": 0}
    assert out["over"] == {
        "state": "listening",
        "starts": 1,
        "status": ["status", "waiting-mic"],
    }
    assert out["starts"] == 2


def test_an_idle_edge_does_not_open_the_mic_beside_another_microphone() -> None:
    out = _run(
        _STARTS
        + """
loop.enable();
loop.onOtherMic(true);
loop.onBusy(false);
const idle = starts();
loop.onOtherMic(false);
console.log(JSON.stringify({ idle, after: starts() }));
"""
    )
    assert out == {"idle": 1, "after": 2}


def test_the_mic_waits_for_another_sessions_audio_and_its_microphone() -> None:
    """Either can end first; the one that is left still holds the mic shut, and
    the status line says which one it is."""
    out = _run(
        _STARTS
        + """
const seen = [];
const status = () => calls.filter((c) => c[0] === "status").pop()[1];
for (const micFirst of [true, false]) {
  loop.enable();
  const run = {}, before = starts();
  loop.onOtherMic(true);
  loop.onOtherPlayback(run);
  const both = status();
  if (micFirst) loop.onOtherMic(false); else loop.onOtherPlaybackDone(run);
  const one = [status(), loop.held, starts() - before];
  if (micFirst) loop.onOtherPlaybackDone(run); else loop.onOtherMic(false);
  seen.push({ both, one, none: [status(), loop.held, starts() - before] });
  loop.disable();
}
console.log(JSON.stringify(seen));
"""
    )
    open_again = ["listening", False, 1]
    assert out == [
        {"both": "waiting", "one": ["waiting", True, 0], "none": open_again},
        {"both": "waiting", "one": ["waiting-mic", True, 0], "none": open_again},
    ]


def test_a_dictation_from_before_the_mode_is_not_sent_beside_another_microphone() -> None:
    """Its words wait in the composer.  The loop's own recording would have
    overtaken it, but the mic was refused for the other one."""
    out = _run(
        """
loop.enable();
loop.onOtherMic(true);
loop.onTranscript("dictated before the mode came on");
console.log(JSON.stringify({ state: state(), sent: calls.filter((c) => c[0] === "send") }));
"""
    )
    assert out == {"state": "listening", "sent": []}


def test_the_mic_closing_for_another_microphone_does_not_reopen_it() -> None:
    out = _run(
        _STARTS
        + """
loop.enable();
loop.onMicState("recording");
loop.onOtherMic(true);
loop.onMicState("idle");                        // the dropped recording has closed
const held = starts();
loop.onOtherMic(false);
console.log(JSON.stringify({ held, after: starts() }));
"""
    )
    assert out == {"held": 1, "after": 2}


def test_turning_the_mode_off_forgets_another_sessions_microphone() -> None:
    out = _run(
        _STARTS
        + """
loop.onOtherMic(true);                          // the mode is off: not the loop's concern
loop.enable();
const first = { held: loop.held, starts: starts() };
loop.onOtherMic(true);
loop.disable();
loop.onOtherMic(false);
loop.enable();
console.log(JSON.stringify({ first, again: { held: loop.held, starts: starts() } }));
"""
    )
    assert out == {"first": {"held": False, "starts": 1}, "again": {"held": False, "starts": 2}}


def test_a_muted_mic_is_left_alone_by_another_sessions_microphone() -> None:
    """There is nothing to close or to open, and the status line goes on
    saying what the user has to know: the mic is off."""
    out = _run(
        """
loop.enable();
loop.setMuted(true);
const before = calls.length;
loop.onOtherMic(true);
const held = loop.held;
loop.onOtherMic(false);
console.log(JSON.stringify({ held, moved: calls.slice(before) }));
"""
    )
    assert out == {"held": True, "moved": []}


def test_unmuting_beside_another_microphone_waits_for_it() -> None:
    out = _run(
        _STARTS
        + """
loop.enable();
loop.setMuted(true);
loop.onOtherMic(true);
loop.setMuted(false);
const mid = { starts: starts(), status: calls[calls.length - 1] };
loop.onOtherMic(false);
console.log(JSON.stringify({ mid, starts: starts() }));
"""
    )
    assert out["mid"] == {"starts": 1, "status": ["status", "waiting-mic"]}
    assert out["starts"] == 2
