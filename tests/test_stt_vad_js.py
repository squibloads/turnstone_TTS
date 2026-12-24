"""Mic auto-stop: the silence decision and the detector wiring in ``stt_mic.js``.

``vadDecision`` is the pure half — the previous state, one frame's speech
probability and the clock go in, the next state and an optional ``"start"`` /
``"stop"`` come out — so the hysteresis is pinned here without a browser.  The
integration half runs the shipped ``createMicController`` against the dictation
fakes and a scripted detector: that the setting gates the detector, that a
``"stop"`` reaches the recorder's ordinary stop path (clip kept, upload made),
and that every teardown edge releases the detector.

The vendored detector is absent in this checkout by design; ``loadVad``
resolves null here, which is exactly the fallback the last tests pin.  A
suite that needs a working detector injects one via ``opts.loadVad``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests._js_harness_helpers import demodulize, node_skip, run_node_source
from tests._stt_js_stubs import MIC_DOM, MIC_STUBS
from tests._tts_js_stubs import TREE_DOM

pytestmark = node_skip

_STATIC = Path(__file__).resolve().parents[1] / "turnstone"
_MODULE = demodulize(_STATIC / "shared_static/stt_mic.js")
_PRELUDE = "\n".join((TREE_DOM, MIC_DOM, MIC_STUBS, _MODULE))

# A detector stand-in with the loader's contract: watch(stream, onProbability)
# returns a handle the controller must release.  `frames` collects the
# per-frame callbacks so a test can replay probabilities on its own clock.
_VAD_FAKE = """
const frames = [];
const handles = [];
const vad = {
  watch(stream, onProbability) {
    const handle = { stream, stopped: false, stop() { this.stopped = true; } };
    handles.push(handle);
    frames.push(onProbability);
    return handle;
  },
};
"""


def _run(body: str) -> Any:
    src = (
        _PRELUDE
        + "\n(async () => {\n"
        + body
        + "\n})().catch((e) => { console.error(e); process.exit(1); });"
    )
    r = run_node_source(src)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


# ---------------------------------------------------------------------------
# The pure decision
# ---------------------------------------------------------------------------


def test_hysteresis_starts_at_the_threshold_and_stops_after_a_full_silence_run() -> None:
    out = _run(
        """
const cfg = { threshold: 0.5, silenceMs: 900 };
let st = null;
const steps = [];
const feed = (p, t) => {
  const r = vadDecision(st, p, t, cfg);
  st = r.state;
  steps.push([t, r.action, st.speaking, st.silentSince]);
};
feed(0.20, 0);      // quiet before anything is said
feed(0.49, 50);     // just under the start threshold: still not speech
feed(0.50, 100);    // the threshold itself counts as speech
feed(0.80, 300);    // still speech
feed(0.20, 400);    // below threshold - 0.15: the silence run starts
feed(0.20, 1299);   // 899 ms of it
feed(0.20, 1300);   // 900 ms: stop
feed(0.20, 1400);   // nothing left to stop
console.log(JSON.stringify(steps));
"""
    )
    assert out == [
        [0, None, False, None],
        [50, None, False, None],
        [100, "start", True, None],
        [300, None, True, None],
        [400, None, True, 400],
        [1299, None, True, 400],
        [1300, "stop", False, None],
        [1400, None, False, None],
    ]


def test_recording_never_stops_before_speech_has_started() -> None:
    out = _run(
        """
const cfg = { threshold: 0.5, silenceMs: 900 };
let st = null;
const actions = [];
for (const t of [0, 900, 5000, 60000]) {
  const r = vadDecision(st, 0.0, t, cfg);
  st = r.state;
  actions.push([r.action, st.speaking]);
}
console.log(JSON.stringify(actions));
"""
    )
    assert out == [[None, False], [None, False], [None, False], [None, False]]


def test_a_blip_above_the_threshold_restarts_the_silence_run_without_a_second_start() -> None:
    out = _run(
        """
const cfg = { threshold: 0.5, silenceMs: 900 };
let st = null;
const steps = [];
const feed = (p, t) => { const r = vadDecision(st, p, t, cfg); st = r.state; steps.push([t, r.action]); return r; };
feed(0.90, 0);     // start
feed(0.10, 100);   // silence from 100
feed(0.60, 700);   // a blip: speech again, so the run restarts
feed(0.10, 800);   // silence from 800
feed(0.10, 1699);  // 899 ms after the restart
const beforeStop = st.speaking;
feed(0.10, 1700);  // 900 ms
console.log(JSON.stringify({ steps, beforeStop }));
"""
    )
    assert out["steps"] == [
        [0, "start"],
        [100, None],
        [700, None],  # the blip resets the clock, it does not re-announce speech
        [800, None],
        [1699, None],
        [1700, "stop"],
    ]
    assert out["beforeStop"] is True


def test_a_level_between_the_thresholds_breaks_the_silence_run() -> None:
    """The documented middle rule: the band is neither speech nor silence.

    It cannot start the recording, and because a stop needs an *unbroken* run
    below ``threshold - 0.15`` it restarts the clock — so one noisy frame
    during a pause does not cut the speaker off.  The cost is that a room
    sitting in the band never auto-stops (raise the threshold, or click).
    """
    out = _run(
        """
const cfg = { threshold: 0.5, silenceMs: 900 };
let st = null;
const steps = [];
const feed = (p, t) => { const r = vadDecision(st, p, t, cfg); st = r.state; steps.push([t, r.action, st.silentSince]); return r; };
feed(0.90, 0);     // start
feed(0.10, 100);   // silence from 100
feed(0.40, 700);   // band (>= 0.35, < 0.5): breaks the run
feed(0.10, 800);   // silence from 800
feed(0.10, 1699);  // 899 ms
const beforeStop = st.speaking;
feed(0.10, 1700);  // 900 ms
console.log(JSON.stringify({ steps, beforeStop }));
"""
    )
    assert out["steps"] == [
        [0, "start", None],
        [100, None, 100],
        [700, None, None],
        [800, None, 800],
        [1699, None, 800],
        [1700, "stop", None],
    ]
    assert out["beforeStop"] is True


def test_a_missing_or_unusable_configuration_falls_back_to_the_registry_defaults() -> None:
    out = _run(
        """
const steps = [];
let st = vadDecision(null, 0.6, 0, null);   // no cfg at all: default threshold 0.5
steps.push([st.action, st.state.speaking]);
st = vadDecision(st.state, 0.1, 100, {});   // default silence 900
const from = st.state.silentSince;
st = vadDecision(st.state, 0.1, 999, { threshold: "nope", silenceMs: "nope" });
const at899 = st.action;
st = vadDecision(st.state, 0.1, 1000, {});
console.log(JSON.stringify({ steps, from, at899, stop: st.action, speaking: st.state.speaking }));
"""
    )
    assert out["steps"] == [["start", True]]
    assert out["from"] == 100
    assert out["at899"] is None
    assert out["stop"] == "stop" and out["speaking"] is False


# ---------------------------------------------------------------------------
# The controller wiring
# ---------------------------------------------------------------------------


def test_auto_stop_ends_the_recording_and_keeps_the_clip() -> None:
    out = _run(
        _VAD_FAKE
        + """
let now = 1000;
Date.now = () => now;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: true, silence_ms: 900, vad_threshold: 0.5 },
  loadVad: async () => vad,
});
m.setAvailable(true);
m.button.click(); await tick();
const armed = frames.length;
frames[0](0.90); now = 1500; frames[0](0.90);
now = 1600; frames[0](0.05);            // silence clock starts
now = 2499; frames[0](0.05);            // 899 ms
const beforeStop = [m.isRecording(), log.fetches.length];
now = 2500; frames[0](0.05);            // 900 ms -> auto-stop
await tick();
const f = log.fetches[0];
console.log(JSON.stringify({
  armed, beforeStop, recording: m.isRecording(),
  url: f.url, file: f.body.get("audio").name,
  handles: handles.length, stopped: handles.map((h) => h.stopped),
  tracksStopped: log.tracks.map((t) => t.stopped),
  announce: log.announce,
}));
"""
    )
    assert out["armed"] == 1
    assert out["beforeStop"] == [True, 0]
    assert out["recording"] is False
    assert out["url"] == "/v1/api/workstreams/w/speech-to-text/stream"
    assert out["file"] == "speech.webm"
    assert out["handles"] == 1 and out["stopped"] == [True]
    assert out["tracksStopped"] == [True]
    assert out["announce"][-1] == "Transcript added to message."


def test_the_decision_marks_only_frames_at_or_above_the_threshold_as_speech() -> None:
    out = _run(
        """
const cfg = { threshold: 0.5, silenceMs: 900 };
const start = vadDecision(null, 0.5, 0, cfg);            // the threshold itself
const more = vadDecision(start.state, 0.9, 100, cfg);
const band = vadDecision(more.state, 0.4, 200, cfg);     // neither speech nor silence
const quiet = vadDecision(band.state, 0.1, 300, cfg);    // the silence clock runs
const before = vadDecision(null, 0.4, 0, cfg);           // nobody has spoken yet
console.log(JSON.stringify([start, more, band, quiet, before].map((r) => r.speech)));
"""
    )
    assert out == [True, True, False, False, False]


def test_the_detector_reports_every_frame_of_speech() -> None:
    """Voice mode restarts its idle countdown on speech, and the clip itself
    ends only after the speech and a run of silence.  So the mic reports each
    frame the detector calls speech, from the first one on, and nothing for
    the frames between them that it does not."""
    out = _run(
        _VAD_FAKE
        + """
let now = 1000;
Date.now = () => now;
const heard = [];
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: true, silence_ms: 900, vad_threshold: 0.5 },
  loadVad: async () => vad,
  onSpeech: () => heard.push(now),
});
m.setAvailable(true);
m.button.click(); await tick();
frames[0](0.05);                        // quiet: nothing to report
const quiet = heard.length;
now = 1200; frames[0](0.90);            // speech starts: reported at once
now = 1300; frames[0](0.95);            // still talking
now = 1400; frames[0](0.05);            // a short dip: not speech, not reported
now = 1500; frames[0](0.90);
now = 2199; frames[0](0.90);
now = 2200; frames[0](0.90);
now = 3300; frames[0](0.90);
console.log(JSON.stringify({ quiet, heard, recording: m.isRecording() }));
"""
    )
    assert out == {
        "quiet": 0,
        "heard": [1200, 1300, 1500, 2199, 2200, 3300],
        "recording": True,
    }


def test_a_one_second_countdown_never_runs_out_while_someone_is_talking() -> None:
    """audio.voice_idle_mute_seconds may be as low as one second.  The mic
    once reported continuing speech only once a second, so a countdown that
    short ran out between two reports in the middle of a sentence and the
    sentence was discarded; a longer one muted up to a second early.  Here a
    listener restarts a one-second count on every report, as voice mode does,
    and steady speech must never let it reach zero."""
    out = _run(
        _VAD_FAKE
        + """
let now = 1000;
Date.now = () => now;
let deadline = null;
let ranOut = 0;
let reports = 0;
let sent = 0;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: true, silence_ms: 900, vad_threshold: 0.5 },
  loadVad: async () => vad,
  onSpeech: () => { reports++; deadline = now + 1000; },
});
m.setAvailable(true);
m.button.click(); await tick();
for (now = 1200; now <= 6200; now += 33) {      // about thirty frames a second
  // A timer due at `deadline` fires before a frame that arrives at or after it.
  if (deadline !== null && now >= deadline) ranOut++;
  frames[0](0.90);
  sent++;
}
console.log(JSON.stringify({ ranOut, everyFrame: reports === sent, sent }));
"""
    )
    assert out == {"ranOut": 0, "everyFrame": True, "sent": 152}


def test_noise_under_the_speech_threshold_is_never_reported_as_speech() -> None:
    """Sound between the two thresholds keeps a clip from ending and is not
    speech.  After one sound that crossed the threshold, a room that sits in
    that band must report nothing more, or a listener that restarts a
    countdown on speech would never see it run out."""
    out = _run(
        _VAD_FAKE
        + """
let now = 1000;
Date.now = () => now;
const heard = [];
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: true, silence_ms: 900, vad_threshold: 0.5 },
  loadVad: async () => vad,
  onSpeech: () => heard.push(now),
});
m.setAvailable(true);
m.button.click(); await tick();
now = 1200; frames[0](0.90);            // one sound crosses the threshold
for (now = 1300; now <= 9000; now += 100) frames[0](0.40);   // then the band
console.log(JSON.stringify({ heard, recording: m.isRecording() }));
"""
    )
    assert out == {"heard": [1200], "recording": True}


def test_the_setting_off_leaves_click_to_stop_untouched_and_never_loads_the_detector() -> None:
    out = _run(
        _VAD_FAKE
        + """
let loads = 0;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: false, silence_ms: 900, vad_threshold: 0.5 },
  loadVad: async () => { loads++; return vad; },
});
m.button.click(); await tick();
const during = [loads, frames.length, m.isRecording()];
m.button.click(); await tick();
console.log(JSON.stringify({ during, loads, fetches: log.fetches.length, recording: m.isRecording() }));
"""
    )
    assert out["during"] == [0, 0, True]
    assert out["loads"] == 0
    assert out["fetches"] == 1 and out["recording"] is False


def test_a_detector_that_cannot_load_leaves_click_to_stop_in_place() -> None:
    out = _run(
        """
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: true, silence_ms: 900, vad_threshold: 0.5 },
  loadVad: async () => null,
});
m.button.click(); await tick();
const during = [m.isRecording(), log.fetches.length];
m.button.click(); await tick();
console.log(JSON.stringify({ during, fetches: log.fetches.length, recording: m.isRecording(), toasts: log.toasts }));
"""
    )
    assert out == {"during": [True, 0], "fetches": 1, "recording": False, "toasts": []}


def test_teardown_releases_the_detector() -> None:
    out = _run(
        _VAD_FAKE
        + """
Date.now = () => 1000;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: true, silence_ms: 900, vad_threshold: 0.5 },
  loadVad: async () => vad,
});
m.button.click(); await tick();
frames[0](0.90);                        // speech started; detector is live
m.destroy(); await tick();
console.log(JSON.stringify({ handles: handles.length, stopped: handles.map((h) => h.stopped),
  tracksStopped: log.tracks.map((t) => t.stopped), fetches: log.fetches.length }));
"""
    )
    assert out == {"handles": 1, "stopped": [True], "tracksStopped": [True], "fetches": 0}


def test_a_clip_that_was_given_up_is_not_handed_over_when_its_silence_ends() -> None:
    """The detector listens until the recorder has closed.  When its silence ended
    in that gap, the stop it asked for took the giving up back: the clip was
    transcribed after all, and its words landed in the message.  A press of the
    microphone button in that gap asks for a second stop too."""
    out = _run(
        _VAD_FAKE
        + """
let now = 1000;
Date.now = () => now;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: true, silence_ms: 900, vad_threshold: 0.5 },
  loadVad: async () => vad,
});
m.button.click(); await tick();
frames[0](0.90); now = 1100; frames[0](0.05);   // speech, then silence from 1100
now = 1990; m.stop(true);                       // given up: the recorder is closing
now = 2000; frames[0](0.05);                    // 900 ms of silence, before it has closed
m.stop();                                       // nor does a press of the button take it back
await tick();
const givenUp = [log.fetches.length, composer.inputEl.value];
m.stop(true);                                   // what every turn does, with nothing to give up
m.button.click(); await tick();                 // the next recording is wanted again
frames[1](0.90); now = 2100; frames[1](0.05);
now = 3000; frames[1](0.05); await tick();
console.log(JSON.stringify({ givenUp, next: [log.fetches.length, composer.inputEl.value] }));
"""
    )
    assert out == {"givenUp": [0, ""], "next": [1, "hello world"]}


_FINISH = (
    _VAD_FAKE
    + """
let now = 1000;
Date.now = () => now;
const texts = [];
const composer = makeComposer();
let loadVad = async () => vad;
const mic = (config) => createMicController({
  composer, base: "", wsId: "w", loadVad: () => loadVad(),
  sttConfig: { auto_stop: true, silence_ms: 5000, vad_threshold: 0.5, ...config },
  onTranscript: (text) => texts.push(text),
});
"""
)


def test_finish_hands_over_a_clip_in_which_speech_was_heard() -> None:
    """The pause has not run out yet, and with a long one that takes a while.  What
    was said is complete all the same, and goes up as it would after the pause."""
    out = _run(
        _FINISH
        + """
const m = mic();
m.start(); await tick();
frames[0](0.90); now = 1500; frames[0](0.05);   // a word, then 500 ms of a 5 s pause
const answer = m.finish();
await tick();
console.log(JSON.stringify({ answer, uploads: log.fetches.length, texts, recording: m.isRecording(),
  released: log.tracks.map((t) => t.stopped) }));
"""
    )
    assert out == {
        "answer": True,
        "uploads": 1,
        "texts": ["hello world"],
        "recording": False,
        "released": [True],
    }


def test_finish_leaves_a_recording_alone_in_which_nothing_was_heard() -> None:
    """There is no sentence to hand over, and a silent clip can come back as words.
    Without auto-stop there is no detector, so nobody can tell.  What was heard in one
    recording says nothing about the next, whose detector may still be loading."""
    out = _run(
        _FINISH
        + """
const seen = {};
const m = mic();
seen.idle = m.finish();
m.start(); await tick();
frames[0](0.40); frames[0](0.05);               // a noise below speech
seen.silent = [m.finish(), m.isRecording()];
frames[0](0.90);
m.finish(); await tick();
seen.over = m.finish();                         // that clip has gone up
let loaded;
loadVad = () => new Promise((resolve) => { loaded = () => resolve(vad); });
m.start(); await tick();
seen.loading = [m.finish(), m.isRecording()];
loaded(); await tick();
seen.next = [m.finish(), m.isRecording()];
m.stop(true); await tick();
const click = mic({ auto_stop: false });
click.start(); await tick();
seen.noDetector = [click.finish(), click.isRecording()];
console.log(JSON.stringify({ ...seen, uploads: log.fetches.length }));
"""
    )
    assert out == {
        "idle": False,
        "silent": [False, True],
        "over": False,
        "loading": [False, True],
        "next": [False, True],
        "noDetector": [False, True],
        "uploads": 1,
    }


def test_finish_while_the_recorder_is_closing_answers_for_the_clip_that_ended() -> None:
    """A recorder closes a moment after it is told to.  A clip whose pause has run out,
    or that was handed over already, is on its way; one that was given up is not."""
    out = _run(
        _FINISH
        + """
const seen = {};
const m = mic();
m.start(); await tick();
frames[0](0.90); now = 1100; frames[0](0.05);
now = 6100; frames[0](0.05);                    // the pause has run out: closing
seen.paused = [m.finish(), m.finish()];
await tick();
seen.uploads = log.fetches.length;
m.start(); await tick();
frames[1](0.90);
m.stop(true);                                   // given up: closing
seen.givenUp = m.finish();
await tick();
seen.after = log.fetches.length;
const click = mic({ auto_stop: false });
click.start(); await tick();
click.stop(false);                              // ended with the button: closing
seen.button = click.finish();
await tick();
console.log(JSON.stringify({ ...seen, all: log.fetches.length }));
"""
    )
    assert out == {
        "paused": [True, True],
        "uploads": 1,
        "givenUp": False,
        "after": 1,
        "button": True,
        "all": 2,
    }


def test_a_pause_that_runs_out_while_the_recorder_is_closing_ends_nothing_twice() -> None:
    """The detector listens until the recorder has closed.  A second stop counted the
    recording as over, so the next one could begin before this clip had been handed in."""
    out = _run(
        _FINISH
        + """
const m = mic();
m.start(); await tick();
frames[0](0.90); now = 1100; frames[0](0.05);
m.finish();                                     // handed over: closing
now = 6100; frames[0](0.05);                    // and now the pause runs out
const closing = m.isRecording();
m.start();
await tick();
console.log(JSON.stringify({ closing, recorders: log.recorders.length, uploads: log.fetches.length, texts }));
"""
    )
    assert out == {"closing": True, "recorders": 1, "uploads": 1, "texts": ["hello world"]}


def test_a_recording_that_ends_before_the_settings_land_never_loads_the_detector() -> None:
    out = _run(
        _VAD_FAKE
        + """
let release;
const gate = new Promise((resolve) => { release = resolve; });
let loads = 0;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  sttConfig: () => gate,
  loadVad: async () => { loads++; return vad; },
});
m.button.click(); await tick();
m.button.click(); await tick();          // clicked stop while the probe is in flight
release({ auto_stop: true, silence_ms: 900, vad_threshold: 0.5 });
await tick();
console.log(JSON.stringify({
  loads, handles: handles.length, fetches: log.fetches.length,
  recording: m.isRecording(), tracksStopped: log.tracks.map((t) => t.stopped),
}));
"""
    )
    assert out == {
        "loads": 0,
        "handles": 0,
        "fetches": 1,
        "recording": False,
        "tracksStopped": [True],
    }


def test_the_settings_ride_their_own_probe_once_per_transport_base() -> None:
    out = _run(
        _VAD_FAKE
        + """
fake.sttConfig = { auto_stop: true, silence_ms: 300, vad_threshold: 0.6 };
let now = 1000;
Date.now = () => now;
const composer = makeComposer();
const m = createMicController({
  composer, base: "/node/n1", wsId: "w",
  loadVad: async () => vad,
});
m.button.click(); await tick();
frames[0](0.90); now = 1100; frames[0](0.05);   // silence clock starts
now = 1399; frames[0](0.05);                    // 299 ms of the route's 300
const beforeStop = m.isRecording();
now = 1400; frames[0](0.05);                    // 300 ms -> stop
await tick();
const stoppedAfterFirst = m.isRecording();
m.button.click(); await tick();                 // a second recording reuses the probe
console.log(JSON.stringify({
  beforeStop, stoppedAfterFirst, recording: m.isRecording(),
  configFetches: log.configFetches, records: log.recorders.length, handles: handles.length,
}));
"""
    )
    assert out["beforeStop"] is True
    assert out["stoppedAfterFirst"] is False
    assert out["recording"] is True  # the second recording is live
    assert out["configFetches"] == ["/node/n1/v1/api/stt/config"]
    assert out["records"] == 2 and out["handles"] == 2


def test_a_failed_settings_probe_falls_back_to_click_to_stop() -> None:
    out = _run(
        _VAD_FAKE
        + """
fake.sttConfig = "error";
let loads = 0;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  loadVad: async () => { loads++; return vad; },
});
m.button.click(); await tick();
const during = [loads, frames.length, m.isRecording()];
m.button.click(); await tick();
console.log(JSON.stringify({ during, fetches: log.fetches.length, toasts: log.toasts }));
"""
    )
    assert out["during"] == [0, 0, True]
    assert out["fetches"] == 1
    assert out["toasts"] == []


# ---------------------------------------------------------------------------
# onAutoStop: whether the detector is watching this recording
# ---------------------------------------------------------------------------

# One recording with auto-stop on; `mk(extra)` builds the mic, `armed` is every
# report it made.
_ARM = """
const armed = [];
const composer = makeComposer();
const mk = (extra) => createMicController(Object.assign({
  composer, base: "", wsId: "w",
  sttConfig: { auto_stop: true, silence_ms: 900, vad_threshold: 0.5 },
  onAutoStop: (on) => armed.push(on),
}, extra));
"""


def _armed(setup: str) -> Any:
    return _run(
        _VAD_FAKE
        + _ARM
        + setup
        + """
m.button.click(); await tick();
console.log(JSON.stringify({ armed, recording: m.isRecording(), toasts: log.toasts }));
"""
    )


def test_each_recording_the_detector_watches_reports_armed_once() -> None:
    out = _run(
        _VAD_FAKE
        + _ARM
        + """
const m = mk({ loadVad: async () => vad });
m.button.click(); await tick();
const first = armed.slice();
m.stop(true); await tick();
m.button.click(); await tick();
console.log(JSON.stringify({ first, armed, handles: handles.length }));
"""
    )
    assert out == {"first": [True], "armed": [True, True], "handles": 2}


def test_a_recording_the_detector_does_not_watch_reports_unarmed() -> None:
    """A hands-free pane leaves the end of a clip to the detector, so it has
    to hear when there is none.  The recording itself carries on as before."""
    unarmed = {"armed": [False], "recording": True, "toasts": []}
    # The detector did not load.
    assert _armed("const m = mk({ loadVad: async () => null });") == unarmed
    assert (
        _armed("const m = mk({ loadVad: async () => { throw new Error('no module'); } });")
        == unarmed
    )
    # It loaded and could not start on this stream.
    assert (
        _armed(
            "vad.watch = () => { throw new Error('no audio graph'); };\nconst m = mk({ loadVad: async () => vad });"
        )
        == unarmed
    )
    assert _armed("vad.watch = () => null;\nconst m = mk({ loadVad: async () => vad });") == unarmed
    # The mic's own read of the setting says off, whatever the pane believes.
    assert (
        _armed(
            "const m = mk({ sttConfig: { auto_stop: false, silence_ms: 900, vad_threshold: 0.5 }, loadVad: async () => vad });"
        )
        == unarmed
    )


def test_a_failed_settings_probe_reports_unarmed() -> None:
    out = _run(
        _VAD_FAKE
        + """
fake.sttConfig = "error";
const armed = [];
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  loadVad: async () => vad,
  onAutoStop: (on) => armed.push(on),
});
m.button.click(); await tick();
console.log(JSON.stringify({ armed, recording: m.isRecording() }));
"""
    )
    assert out == {"armed": [False], "recording": True}


def test_a_recording_that_ends_before_the_detector_settles_reports_nothing() -> None:
    out = _run(
        _VAD_FAKE
        + _ARM
        + """
let give;
const m = mk({ loadVad: () => new Promise((resolve) => { give = resolve; }) });
m.button.click(); await tick();
m.stop(true); await tick();              // the recording is over
give(vad); await tick();
const late = armed.slice();
give = null;
const n = mk({ loadVad: () => new Promise((resolve) => { give = resolve; }) });
n.button.click(); await tick();
n.stop(true); await tick();
give(null); await tick();                // ... and so is one whose detector never came
console.log(JSON.stringify({ late, armed, stopped: handles.map((h) => h.stopped) }));
"""
    )
    assert out == {"late": [], "armed": [], "stopped": []}


def test_a_throwing_hook_is_told_once_and_does_not_disturb_the_recording() -> None:
    out = _run(
        _VAD_FAKE
        + _ARM
        + """
const m = mk({ loadVad: async () => vad,
  onAutoStop: (on) => { armed.push(on); throw new Error("pane bug"); } });
m.button.click(); await tick();
console.log(JSON.stringify({ armed, recording: m.isRecording(), handles: handles.length,
  stopped: handles.map((h) => h.stopped) }));
"""
    )
    assert out == {"armed": [True], "recording": True, "handles": 1, "stopped": [False]}
