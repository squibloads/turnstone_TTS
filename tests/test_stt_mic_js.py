"""The dictation mic module (``shared_static/stt_mic.js``).

The shipped ``createMicController`` is evaluated in node against the fakes in
``_stt_js_stubs`` (a tree DOM plus controllable ``getUserMedia`` /
``MediaRecorder`` / transcription route), so these cover the recorder state
machine, the upload and the transcript streaming for every pane that mounts it.
How a pane wires the module is covered where the pane is
(``test_stt_coordinator_js``); the interactive pane's teardown, which has no
test file of its own, is run here against the real controller.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests._js_harness_helpers import (
    demodulize,
    extract_braced,
    node_skip,
    run_node_source,
    strip_js_comments,
)
from tests._stt_js_stubs import MIC_DOM, MIC_STUBS
from tests._tts_js_stubs import TREE_DOM

pytestmark = node_skip

_STATIC = Path(__file__).resolve().parents[1] / "turnstone"
_MODULE = demodulize(_STATIC / "shared_static/stt_mic.js")
_INTERACTIVE = (_STATIC / "shared_static/interactive.js").read_text(encoding="utf-8")
_PRELUDE = "\n".join((TREE_DOM, MIC_DOM, MIC_STUBS, _MODULE))


def _run(body: str) -> Any:
    src = (
        _PRELUDE
        + f"\n(async () => {{\n{body}\n}})().catch((e) => {{ console.error(e); process.exit(1); }});"
    )
    r = run_node_source(src)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_button_joins_the_action_row_before_send_and_stays_hidden_until_available() -> None:
    out = _run(
        """
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
const row = composer.actionsRowEl;
const hidden = m.button.style.display;
m.setAvailable(true);
const shown = [m.button.style.display, row.classList.contains("has-mic")];
m.setAvailable(false);
console.log(JSON.stringify({
  order: row.children.map((c) => c.className.split(" ")[0]), hidden, shown,
  off: [m.button.style.display, row.classList.contains("has-mic")],
  label: m.button.attrs["aria-label"], pressed: m.button.attrs["aria-pressed"],
}));
"""
    )
    assert out["order"] == ["composer-mic-btn", "composer-send"]
    assert out["hidden"] == "none"
    assert out["shown"] == ["", True]
    assert out["off"] == ["none", False]
    assert out["label"] == "Record speech to text" and out["pressed"] == "false"


def test_a_composer_without_an_action_row_gets_no_button() -> None:
    out = _run(
        """
const m = createMicController({ composer: { inputEl: null }, base: "", wsId: "w" });
m.setAvailable(true); m.syncBusy(); m.stop(true); m.destroy();
console.log(JSON.stringify({ button: m.button }));
"""
    )
    assert out == {"button": None}


def test_record_then_stop_uploads_and_streams_the_transcript_into_the_composer() -> None:
    out = _run(
        """
const composer = makeComposer("typed earlier  ");
const m = createMicController({ composer, base: "/node/n1", wsId: "ws 1", announce: (s) => log.announce.push(s) });
m.setAvailable(true);
m.button.click(); await tick();
const rec = { on: m.isRecording(), pressed: m.button.attrs["aria-pressed"], label: m.button.attrs["aria-label"],
  icon: m.button.children[0].className, mime: log.recorders[0].requested };
m.button.click(); await tick();
const f = log.fetches[0];
console.log(JSON.stringify({
  rec, url: f.url, method: f.method, file: f.body.get("audio").name,
  value: composer.inputEl.value, inputs: composer.inputEl.inputs, focused: composer.inputEl.focused,
  after: [m.isRecording(), m.button.disabled, m.button.classList.contains("is-busy")],
  tracksStopped: log.tracks.map((t) => t.stopped), announce: log.announce, toasts: log.toasts,
}));
"""
    )
    assert out["rec"] == {
        "on": True,
        "pressed": "true",
        "label": "Stop recording and transcribe",
        "icon": "composer-mic-icon icon-stop",
        "mime": {"mimeType": "audio/webm;codecs=opus"},
    }
    assert out["url"] == "/node/n1/v1/api/workstreams/ws%201/speech-to-text/stream"
    assert out["method"] == "POST" and out["file"] == "speech.webm"
    # Text typed while transcribing is kept, the first delta is joined with a
    # single space, later deltas append, and each one wakes the composer's
    # auto-resize / send-enable listeners.
    assert out["value"] == "typed earlier hello world"
    assert out["inputs"] == 2 and out["focused"] is True
    assert out["after"] == [False, False, False]
    assert out["tracksStopped"] == [True]
    assert out["announce"] == [
        "Recording. Activate the microphone button again to stop.",
        "Transcribing…",
        "Transcript added to message.",
    ]
    assert out["toasts"] == []


def test_the_clip_type_picks_the_upload_extension() -> None:
    out = _run(
        """
fake.supported = ["audio/ogg;codecs=opus"];
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.button.click(); await tick();
const requested = log.recorders[0].requested;
log.recorders[0].mimeType = "audio/ogg;codecs=opus";
m.button.click(); await tick();
console.log(JSON.stringify({ requested, file: log.fetches[0].body.get("audio").name }));
"""
    )
    assert out == {"requested": {"mimeType": "audio/ogg;codecs=opus"}, "file": "speech.ogg"}


def test_permission_denial_disables_the_button_with_guidance() -> None:
    out = _run(
        """
fake.gum = "deny";
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.setAvailable(true);
m.button.click(); await tick();
const msg = "Microphone blocked — enable it in your browser's site settings";
const denied = [m.button.disabled, m.button.title, m.button.attrs["aria-label"], m.isDenied(), m.isRecording()];
m.syncBusy();                                    // an idle edge must not re-enable a blocked mic
console.log(JSON.stringify({ denied, msg, still: m.button.disabled, toasts: log.toasts, fetches: log.fetches.length }));
"""
    )
    assert out["denied"] == [True, out["msg"], out["msg"], True, False]
    assert out["still"] is True
    assert out["toasts"] == [["Microphone access was denied", "error"]]
    assert out["fetches"] == 0


def test_an_unsupported_browser_says_so_and_does_not_record() -> None:
    out = _run(
        """
Object.defineProperty(globalThis, "navigator", { configurable: true, value: {} });
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.button.click(); await tick();
console.log(JSON.stringify({ toasts: log.toasts, on: m.isRecording(), recorders: log.recorders.length }));
"""
    )
    assert out == {
        "toasts": [["Microphone capture is not supported in this browser", "error"]],
        "on": False,
        "recorders": 0,
    }


def test_a_busy_pane_cannot_start_and_going_busy_abandons_the_recording() -> None:
    out = _run(
        """
let busy = true;
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w", isBusy: () => busy });
m.button.click(); await tick();
const blocked = [m.isRecording(), log.recorders.length];
busy = false; m.syncBusy();
const idle = m.button.disabled;
m.button.click(); await tick();
const recording = m.isRecording();
busy = true; m.syncBusy(); await tick();         // the turn started while recording
console.log(JSON.stringify({ blocked, idle, recording, after: [m.isRecording(), m.button.disabled],
  tracksStopped: log.tracks.map((t) => t.stopped), fetches: log.fetches.length }));
"""
    )
    assert out["blocked"] == [False, 0]
    assert out["idle"] is False and out["recording"] is True
    assert out["after"] == [False, True]
    assert out["tracksStopped"] == [True]
    assert out["fetches"] == 0  # the clip was discarded, not transcribed


def test_stopping_while_the_permission_prompt_is_open_releases_the_late_stream() -> None:
    out = _run(
        """
fake.gum = "pending";
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.button.click(); await tick();
m.stop(true);                                    // reset / pane teardown while the prompt is up
fake.pendingGum(); await tick();                  // the user grants it afterwards
console.log(JSON.stringify({ on: m.isRecording(), recorders: log.recorders.length, tracksStopped: log.tracks.map((t) => t.stopped) }));
"""
    )
    assert out == {"on": False, "recorders": 0, "tracksStopped": [True]}


def test_a_second_press_while_the_permission_prompt_is_open_asks_only_once() -> None:
    out = _run(
        """
fake.gum = "pending";
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.button.click(); await tick();
m.button.click(); await tick();                  // pressed again before the browser answered
const asked = fake.pendingGums.length;
fake.pendingGums.forEach((p) => p.grant()); await tick();
console.log(JSON.stringify({ asked, on: m.isRecording(), recorders: log.recorders.length,
  tracksStopped: log.tracks.map((t) => t.stopped) }));
"""
    )
    assert out == {"asked": 1, "on": True, "recorders": 1, "tracksStopped": [False]}


def test_a_restart_during_the_permission_prompt_adopts_one_stream_and_releases_the_other() -> None:
    # Stop then start while the first request is still waiting (a reset, or voice
    # mode's mute and unmute).  Both requests are then granted.  Only the newer
    # one may be adopted: a stream nothing refers to keeps the microphone on with
    # no control left to turn it off.
    out = _run(
        """
fake.gum = "pending";
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.button.click(); await tick();
m.stop(true);
m.button.click(); await tick();
const asked = fake.pendingGums.length;
fake.pendingGums[0].grant(); await tick();
fake.pendingGums[1].grant(); await tick();
const live = { on: m.isRecording(), recorders: log.recorders.length, tracksStopped: log.tracks.map((t) => t.stopped) };
m.destroy(); await tick();
console.log(JSON.stringify({ asked, live, afterDestroy: log.tracks.map((t) => t.stopped) }));
"""
    )
    assert out["asked"] == 2
    assert out["live"] == {"on": True, "recorders": 1, "tracksStopped": [True, False]}
    assert out["afterDestroy"] == [True, True]


def test_a_replaced_request_that_fails_does_not_block_the_microphone() -> None:
    out = _run(
        """
fake.gum = "pending";
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.button.click(); await tick();
m.stop(true);
m.button.click(); await tick();
fake.pendingGums[0].deny(); await tick();        // the request that was cancelled and replaced
const mid = [m.isDenied(), m.button.disabled, log.toasts.length];
fake.pendingGums[1].grant(); await tick();
console.log(JSON.stringify({ mid, on: m.isRecording(), recorders: log.recorders.length }));
"""
    )
    assert out == {"mid": [False, False, 0], "on": True, "recorders": 1}


def test_a_replaced_request_that_fails_late_leaves_the_live_recording_alone() -> None:
    # The same two requests settling the other way round: the newer one is
    # granted and recording before the cancelled one fails.  The failure belongs
    # to a request nothing is waiting on, so it must not end the recording or
    # mark the microphone blocked.
    out = _run(
        """
fake.gum = "pending";
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.button.click(); await tick();
m.stop(true);
m.button.click(); await tick();
fake.pendingGums[1].grant(); await tick();       // the newer request is recording
fake.pendingGums[0].deny(); await tick();        // then the cancelled one fails
console.log(JSON.stringify({ on: m.isRecording(), denied: m.isDenied(), disabled: m.button.disabled,
  tracksStopped: log.tracks.map((t) => t.stopped), toasts: log.toasts.length }));
"""
    )
    assert out == {
        "on": True,
        "denied": False,
        "disabled": False,
        "tracksStopped": [False],
        "toasts": 0,
    }


def test_a_recording_that_closes_late_leaves_the_next_one_alone() -> None:
    """A recorder takes a moment to close.  One that began in that moment lost its
    microphone to the old one, and the clip given up before it was transcribed."""
    out = _run(
        """
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.setAvailable(true);
m.button.click(); await tick();
const old = log.recorders[0], close = old.stop.bind(old);
old.stop = () => { old.state = "inactive"; };    // it closes later
m.stop(true); m.stop(true);                      // given up; a busy pane says so twice
m.button.click(); await tick();                  // the next recording has begun
close(); await tick();                           // ... and only now the old one has closed
const late = [log.fetches.length, m.isRecording(), log.tracks.map((t) => t.stopped)];
const label = m.button.attrs["aria-label"];
m.button.click(); await tick();
console.log(JSON.stringify({ late, label, after: [log.fetches.length, composer.inputEl.value] }));
"""
    )
    assert out["late"] == [0, True, [True, False]]
    assert out["label"] == "Stop recording and transcribe"
    assert out["after"] == [1, "hello world"]


def test_a_cancelled_request_that_fails_with_no_replacement_still_blocks_the_microphone() -> None:
    # Nothing replaced it, so its refusal is the newest answer the browser gave.
    out = _run(
        """
fake.gum = "pending";
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.button.click(); await tick();
m.stop(true);
fake.pendingGums[0].deny(); await tick();
console.log(JSON.stringify({ on: m.isRecording(), denied: m.isDenied(), disabled: m.button.disabled }));
"""
    )
    assert out == {"on": False, "denied": True, "disabled": True}


def test_the_recording_timer_labels_the_button_and_stops_with_the_clip() -> None:
    out = _run(
        """
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.button.click(); await tick();
const realNow = Date.now; const t0 = realNow();
Date.now = () => t0 + 65000;
log.timers[0][0]();                               // one tick of the 500ms interval
const label = m.button.title;
Date.now = realNow;
m.button.click(); await tick();
console.log(JSON.stringify({ label, interval: log.timers[0][1], cleared: log.cleared.length > 0 }));
"""
    )
    assert out["label"] == "Recording 1:05 — activate to stop"
    assert out["interval"] == 500 and out["cleared"] is True


def test_a_pane_that_owns_the_button_label_keeps_it_through_the_recording_timer() -> None:
    """In hands-free voice mode the button is the mic on/off switch and the
    pane labels it.  The recording timer wrote "activate to stop" over that
    label twice a second, so the tooltip promised to stop and send a clip that
    the press mutes and discards."""
    out = _run(
        """
const composer = makeComposer();
let owned = true;
const m = createMicController({ composer, base: "", wsId: "w", ownsLabel: () => owned });
m.button.click(); await tick();
m.button.title = "the pane's label";
log.timers[0][0]();                               // one tick of the 500ms interval
const kept = m.button.title;
owned = false;
log.timers[0][0]();
const released = m.button.title;
m.button.click(); await tick();
console.log(JSON.stringify({ kept, released }));
"""
    )
    assert out["kept"] == "the pane's label"
    assert out["released"].startswith("Recording 0:0")


def test_server_refusal_and_silence_are_reported_not_inserted() -> None:
    out = _run(
        """
const composer = makeComposer("keep");
const m = createMicController({ composer, base: "", wsId: "w" });
fake.stt = "error";
m.button.click(); await tick(); m.button.click(); await tick();
fake.stt = "empty";
m.button.click(); await tick(); m.button.click(); await tick();
console.log(JSON.stringify({ toasts: log.toasts, value: composer.inputEl.value, enabled: !m.button.disabled }));
"""
    )
    assert out["toasts"] == [["STT is not configured", "error"], ["No speech detected", "error"]]
    assert out["value"] == "keep" and out["enabled"] is True


def test_no_workstream_means_no_upload() -> None:
    out = _run(
        """
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: () => "" });
m.button.click(); await tick(); m.button.click(); await tick();
console.log(JSON.stringify({ fetches: log.fetches.length, tracksStopped: log.tracks.map((t) => t.stopped) }));
"""
    )
    assert out == {"fetches": 0, "tracksStopped": [True]}


def test_a_destroyed_interactive_pane_aborts_its_transcription() -> None:
    """destroy() is a closure in createInteractivePane, so its real source runs
    against the pane's real voice teardown and a real controller.  Stopping the
    recorder is not enough: a transcription still streaming would write into the
    detached composer and toast when it failed."""
    methods = ",\n".join(
        extract_braced(_INTERACTIVE, sig)
        for sig in ("_stopTurnActivity() {", "_stopRecording(discard) {")
    )
    destroy = strip_js_comments(extract_braced(_INTERACTIVE, "    destroy() {"))
    out = _run(
        """
fake.stt = "hang";
const composer = makeComposer();
const pane = {
"""
        + methods
        + """,
  _mic: createMicController({ composer, base: "", wsId: "w" }),
  _reasoningActivity: { finish() {} }, _stopTTS() {},
  sync: { destroy() {} }, _clearAgentTracking() {}, _scrollFollow: { destroy() {} },
  _unregisterTranscriptScroller: null, el: null,
};
pane._mic.setAvailable(true);
pane._mic.button.click(); await tick(); pane._mic.button.click(); await tick();
const before = log.fetches.length === 1 && !log.fetches[0].signal.aborted;
let active = true, connected = true;
const ctl = {
"""
        + destroy
        + """
};
ctl.destroy(); await tick();
console.log(JSON.stringify({ before, aborted: log.fetches[0].signal.aborted, toasts: log.toasts,
  row: composer.actionsRowEl.children.map((c) => c.className.split(" ")[0]) }));
"""
    )
    assert out == {"before": True, "aborted": True, "toasts": [], "row": ["composer-send"]}


def test_destroy_releases_the_microphone_aborts_a_transcription_and_removes_the_button() -> None:
    out = _run(
        """
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.setAvailable(true);
m.button.click(); await tick();
m.destroy(); await tick();
const recording = { on: m.isRecording(), tracksStopped: log.tracks.map((t) => t.stopped), fetches: log.fetches.length };

fake.stt = "hang";
const m2 = createMicController({ composer, base: "", wsId: "w" });
m2.button.click(); await tick(); m2.button.click(); await tick();
const inflight = log.fetches[0].signal.aborted;
m2.destroy(); await tick();
console.log(JSON.stringify({ recording, inflight, aborted: log.fetches[0].signal.aborted,
  row: composer.actionsRowEl.children.map((c) => c.className.split(" ")[0]), toasts: log.toasts }));
"""
    )
    assert out["recording"] == {"on": False, "tracksStopped": [True], "fetches": 0}
    assert out["inflight"] is False and out["aborted"] is True
    assert out["row"] == ["composer-send"]
    assert out["toasts"] == []  # a destroyed pane's own abort is not an error to show


def test_an_on_toggle_hook_that_claims_the_click_skips_recording() -> None:
    """Voice mode reuses the button as a mic on/off switch: a hook returning
    true owns the click, anything else leaves dictation exactly as it was."""
    out = _run(
        """
let claim = true, seen = 0;
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w",
  onToggle: () => { seen++; return claim; } });
m.button.click(); await tick();
const claimed = [m.isRecording(), log.recorders.length];
claim = false;
m.button.click(); await tick();
console.log(JSON.stringify({ seen, claimed, recording: m.isRecording() }));
"""
    )
    assert out["seen"] == 2
    assert out["claimed"] == [False, 0]
    assert out["recording"] is True


def test_frame_capture_is_not_even_constructed_when_the_setting_is_off() -> None:
    """The default is off, and off must mean today's path: no module load, no
    factory call, no frame request, no change to the clip upload."""
    out = _run(
        """
let built = 0;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: false, silence_ms: 900, vad_threshold: 0.5 },
  frameSession: () => { built++; return { start: async () => true, stop() {} }; },
});
m.button.click(); await tick();
m.button.click(); await tick();
console.log(JSON.stringify({ built, uploads: log.fetches.length, tracksStopped: log.tracks.map((t) => t.stopped) }));
"""
    )
    assert out == {"built": 0, "uploads": 1, "tracksStopped": [True]}


def test_frame_capture_rides_the_recording_and_stops_with_it() -> None:
    out = _run(
        """
const calls = [];
const sessions = [];
const composer = makeComposer();
const m = createMicController({
  composer, base: "/node/n1", wsId: "ws 1",
  sttConfig: { auto_stop: false, silence_ms: 900, vad_threshold: 0.5,
    frame_capture: true, segment_gap_ms: 400, frame_capture_max_seconds: 600 },
  onSegment: () => {},
  frameSession: (opts) => {
    const session = {
      started: null, stopped: 0,
      start(stream) { this.started = !!stream; return Promise.resolve(true); },
      stop() { this.stopped++; },
    };
    calls.push(opts); sessions.push(session);
    return session;
  },
});
m.button.click(); await tick();
const live = { start: sessions[0].started, stopped: sessions[0].stopped };
m.button.click(); await tick();
console.log(JSON.stringify({
  calls: calls.map((c) => [c.base, c.wsId, c.segmentGapMs, c.maxSeconds, typeof c.onSegment, typeof c.onError]),
  live, stopped: sessions[0].stopped, uploads: log.fetches.length,
}));
"""
    )
    assert out["calls"] == [["/node/n1", "ws 1", 400, 600, "function", "function"]]
    assert out["live"] == {"start": True, "stopped": 0}
    assert out["stopped"] == 1
    assert out["uploads"] == 1  # the clip path is untouched


def test_a_frame_capture_failure_never_costs_the_dictation() -> None:
    out = _run(
        """
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: false, silence_ms: 900, vad_threshold: 0.5,
    frame_capture: true, segment_gap_ms: 250, frame_capture_max_seconds: 300 },
  frameSession: () => ({
    start: () => Promise.reject(new Error("AudioWorklet is not supported")),
    stop() {},
  }),
});
m.button.click(); await tick();
m.button.click(); await tick();
console.log(JSON.stringify({
  uploads: log.fetches.length, value: composer.inputEl.value,
  toasts: log.toasts, tracksStopped: log.tracks.map((t) => t.stopped),
}));
"""
    )
    assert out["uploads"] == 1
    assert out["value"] == "hello world"
    assert out["toasts"] == []  # groundwork failures are not a user problem
    assert out["tracksStopped"] == [True]


def test_stopping_while_the_frame_session_starts_releases_it_once() -> None:
    """The worklet module load is asynchronous; a teardown during it must stop
    the graph the session is already building, and the late resolution must not
    resurrect or double-release it."""
    out = _run(
        """
let release = null, stops = 0, starts = 0;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: false, silence_ms: 900, vad_threshold: 0.5,
    frame_capture: true, segment_gap_ms: 250, frame_capture_max_seconds: 300 },
  frameSession: () => ({
    start() { starts++; return new Promise((r) => { release = r; }); },
    stop() { stops++; },
  }),
});
m.button.click(); await tick();
const during = { starts, stops };
m.button.click(); await tick();     // stop the recording while start() is pending
const atStop = stops;
release(true); await tick();
console.log(JSON.stringify({ during, atStop, after: stops }));
"""
    )
    assert out["during"] == {"starts": 1, "stops": 0}
    assert out["atStop"] == 1
    assert out["after"] == 1


def test_frame_capture_needs_a_workstream_to_belong_to() -> None:
    out = _run(
        """
let built = 0;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: () => "",
  sttConfig: { auto_stop: false, silence_ms: 900, vad_threshold: 0.5,
    frame_capture: true, segment_gap_ms: 250, frame_capture_max_seconds: 300 },
  frameSession: () => { built++; return { start: async () => true, stop() {} }; },
});
m.button.click(); await tick();
m.button.click(); await tick();
console.log(JSON.stringify({ built, uploads: log.fetches.length }));
"""
    )
    assert out == {"built": 0, "uploads": 0}


def test_the_state_report_follows_the_buttons_own_repaint() -> None:
    """A pane that relabels the button (voice mode's mic switch) repaints it in
    onState.  That holds only while the mic paints first on every recording
    edge, including the recorder's late stop after a discard."""
    out = _run(
        """
const composer = makeComposer();
const seen = [];
const m = createMicController({
  composer, base: "", wsId: "w",
  onState: (s) => seen.push([s, m.button.attrs["aria-pressed"], m.button.attrs["aria-label"]]),
});
m.button.click(); await tick();                  // recording
m.stop(true); await tick();                      // discard: the recorder stops later
console.log(JSON.stringify({ seen }));
"""
    )
    assert out["seen"] == [
        ["recording", "true", "Stop recording and transcribe"],
        ["idle", "false", "Record speech to text"],
    ]


# ---------------------------------------------------------------------------
# The open microphones of the page
# ---------------------------------------------------------------------------
# A pane sees only its own controller, so the module keeps the page's record of
# the microphones that are open and tells whoever watches it of every change.

_PAGE = """
const a = createMicController({ composer: makeComposer(), base: "", wsId: "a" });
let busy = false;
const b = createMicController({ composer: makeComposer(), base: "", wsId: "b", isBusy: () => busy });
const calls = [];
const unwatch = watchMics(() => calls.push([otherMicOpen(a), otherMicOpen(b)]));
"""


def test_an_open_microphone_is_known_to_the_other_panes_of_the_page() -> None:
    out = _run(
        _PAGE
        + """
const before = [otherMicOpen(a), otherMicOpen(b)];
b.button.click(); await tick();                  // someone dictates in pane b
const during = [otherMicOpen(a), otherMicOpen(b)];
b.button.click(); await tick();
unwatch();
b.button.click(); await tick();
console.log(JSON.stringify({ before, during, calls, unwatched: otherMicOpen(a) }));
"""
    )
    assert out["before"] == [False, False]
    assert out["during"] == [True, False]  # a pane's own microphone is not another one
    assert out["calls"] == [[True, False], [False, False]]
    assert out["unwatched"] is True  # on the record as before, with nobody to tell


def test_every_way_a_recording_ends_takes_it_off_the_record_at_once() -> None:
    """A recorder takes a moment to close, and hears nothing more in it.  A
    pane that waits for this microphone must not wait for the browser as well,
    and is told of the end once."""
    out = _run(
        _PAGE
        + """
const ways = {
  press: () => b.button.click(),
  discarded: () => b.stop(true),
  busy: () => { busy = true; b.syncBusy(); busy = false; b.syncBusy(); },
  closed: () => b.destroy(),                     // last: the controller is gone after it
};
const seen = {};
for (const [name, end] of Object.entries(ways)) {
  calls.length = 0;
  b.button.click(); await tick();
  const rec = log.recorders[log.recorders.length - 1], close = rec.stop.bind(rec);
  rec.stop = () => { rec.state = "inactive"; setTimeout(close, 5); };
  const track = log.tracks[log.tracks.length - 1];
  end();
  seen[name] = [otherMicOpen(a), track.stopped, calls.length];
  await new Promise((r) => setTimeout(r, 20)); await tick();
  seen[name].push(track.stopped, calls.length);
}
console.log(JSON.stringify(seen));
"""
    )
    assert out == {
        name: [False, False, 2, True, 2] for name in ("press", "discarded", "busy", "closed")
    }


def test_a_recording_that_ends_by_itself_leaves_the_record() -> None:
    out = _run(
        _PAGE
        + """
b.button.click(); await tick();
const rec = log.recorders[0];
rec.state = "inactive";                          // the device went away
rec.l.stop.forEach((f) => f()); await tick();
console.log(JSON.stringify({ open: otherMicOpen(a), calls }));
"""
    )
    assert out == {"open": False, "calls": [[True, False], [False, False]]}


def test_a_request_that_opens_no_microphone_is_never_on_the_record() -> None:
    out = _run(
        _PAGE
        + """
fake.gum = "pending";
b.button.click(); await tick();                  // the permission prompt is up
const asking = otherMicOpen(a);
b.stop(true);
fake.pendingGum(); await tick();                 // granted after the request was given up
fake.gum = "deny";
b.button.click(); await tick();
console.log(JSON.stringify({ asking, open: otherMicOpen(a), calls }));
"""
    )
    assert out == {"asking": False, "open": False, "calls": []}


def test_a_recording_that_closes_late_leaves_the_next_one_on_the_record() -> None:
    out = _run(
        _PAGE
        + """
b.button.click(); await tick();
const old = log.recorders[0], close = old.stop.bind(old);
old.stop = () => { old.state = "inactive"; };    // it closes later
b.stop(true); b.stop(true);
b.button.click(); await tick();                  // the next recording has begun
const next = otherMicOpen(a);
close(); await tick();                           // ... and only now the old one has closed
console.log(JSON.stringify({ next, after: otherMicOpen(a), calls: calls.length }));
"""
    )
    assert out == {"next": True, "after": True, "calls": 3}


def test_a_watcher_that_fails_costs_neither_the_recording_nor_the_other_watchers() -> None:
    out = _run(
        """
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
let told = 0;
watchMics(() => { throw new Error("a pane torn down mid-way"); });
watchMics(() => { told++; });
m.button.click(); await tick();
const on = m.isRecording();
m.button.click(); await tick();
console.log(JSON.stringify({ on, told, denied: m.isDenied(), value: composer.inputEl.value }));
"""
    )
    assert out == {"on": True, "told": 2, "denied": False, "value": "hello world"}
