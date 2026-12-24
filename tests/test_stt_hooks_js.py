"""The dictation mic's hands-free hooks (``shared_static/stt_mic.js``).

A hands-free pane needs two things from the mic that a click-to-dictate pane
does not: the text one clip added, once its upload has finished, and the
controller's state (idle / recording / transcribing) as it changes.  These pin
both hooks against the shipped controller, including the edges a voice turn
must not act on — a discarded clip, a failed upload, an empty transcript — and
the ordering the page depends on: the transcript is handed over while the
controller still reports ``transcribing``, before it settles back to ``idle``.

The controller without hooks is unchanged; that is the territory of
``test_stt_mic_js``, which this suite runs beside.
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


def test_on_transcript_gets_only_the_clip_text_once_the_stream_finishes() -> None:
    out = _run(
        """
fake.chunks = ["hello ", "wor", "ld  "];
const said = [];
const composer = makeComposer("typed earlier  ");
const perDelta = [];                    // said.length at each composer insertion
composer.inputEl.addEventListener("input", () => perDelta.push(said.length));
const m = createMicController({
  composer, base: "", wsId: "w",
  onTranscript: (text) => said.push(text),
});
m.setAvailable(true);
m.button.click(); await tick();
const during = said.slice();            // nothing before the clip is uploaded
m.button.click(); await tick();
console.log(JSON.stringify({
  during, said, perDelta, value: composer.inputEl.value,
  fetches: log.fetches.length, inputs: composer.inputEl.inputs,
}));
"""
    )
    assert out["during"] == []
    # One call, the whole clip joined and trimmed — not the typed prefix, and
    # not the trailing whitespace the composer insertion keeps.
    assert out["said"] == ["hello world"]
    # ... and only after the last delta: no insertion saw a transcript yet.
    assert out["perDelta"] == [0, 0, 0]
    assert out["value"] == "typed earlier hello world  "
    assert out["fetches"] == 1
    assert out["inputs"] == 3  # insertion is per delta, exactly as before


def test_no_transcript_hook_for_a_discarded_failed_or_empty_clip() -> None:
    out = _run(
        """
const said = [];
const mk = (extra) => createMicController(Object.assign(
  { composer: makeComposer(), base: "", wsId: "w", onTranscript: (t) => said.push(t) },
  extra || {},
));
// stop(true) abandons the clip
const d = mk(); d.button.click(); await tick(); d.stop(true); await tick();
// the busy edge abandons it the same way
let busy = false;
const b = mk({ isBusy: () => busy }); b.button.click(); await tick();
busy = true; b.syncBusy(); await tick();
// a server refusal leaves no transcript to hand over
fake.stt = "error";
const f = mk(); f.button.click(); await tick(); f.button.click(); await tick();
// so does a stream with no deltas at all ...
fake.stt = "empty";
const e = mk(); e.button.click(); await tick(); e.button.click(); await tick();
// ... and one whose only deltas are whitespace
fake.stt = "stream"; fake.chunks = ["  ", "\\n"];
const wComposer = makeComposer();
const w = mk({ composer: wComposer });
w.button.click(); await tick(); w.button.click(); await tick();
console.log(JSON.stringify({
  said, fetches: log.fetches.length, toasts: log.toasts,
  value: wComposer.inputEl.value,
}));
"""
    )
    assert out["said"] == []
    assert out["fetches"] == 3  # failure, empty and whitespace clips still upload
    assert out["toasts"] == [
        ["STT is not configured", "error"],
        ["No speech detected", "error"],
    ]
    assert out["value"] == "  \n"  # insertion itself is unchanged


def test_on_state_follows_a_kept_clip_from_recording_to_idle() -> None:
    out = _run(
        """
const states = [];
const events = [];
const m = createMicController({
  composer: makeComposer(), base: "", wsId: "w",
  onState: (state) => { states.push(state); events.push(state); },
  onTranscript: (text) => events.push("transcript:" + text),
});
const before = states.slice();          // construction is not a change
m.start(); await tick();
const recording = states.slice();
m.stop(false); await tick();
console.log(JSON.stringify({ before, recording, states, events }));
"""
    )
    assert out["before"] == []
    assert out["recording"] == ["recording"]
    # The page gets the text before the controller settles: it is still
    # "transcribing" when onTranscript runs.
    assert out["states"] == ["recording", "transcribing", "idle"]
    assert out["events"] == ["recording", "transcribing", "transcript:hello world", "idle"]


def test_on_state_returns_to_idle_when_a_clip_is_discarded() -> None:
    out = _run(
        """
const states = [];
const m = createMicController({
  composer: makeComposer(), base: "", wsId: "w",
  onState: (state) => states.push(state),
});
m.start(); await tick();
m.stop(true); await tick();
console.log(JSON.stringify({ states, recording: m.isRecording() }));
"""
    )
    assert out["states"] == ["recording", "idle"]
    assert out["recording"] is False


def test_on_state_returns_to_idle_when_a_recording_is_empty() -> None:
    """There is no upload and no transcript then, so this report is all that tells
    Voice mode to listen again."""
    out = _run(
        """
const states = [];
const m = createMicController({
  composer: makeComposer(), base: "", wsId: "w",
  onState: (state) => states.push(state),
});
m.start(); await tick();
log.recorders[0].l.dataavailable = [];   // the recorder closes without any audio
m.stop(false); await tick();
console.log(JSON.stringify({ states, uploads: log.fetches.length, recording: m.isRecording() }));
"""
    )
    assert out == {"states": ["recording", "idle"], "uploads": 0, "recording": False}


def test_on_state_returns_to_idle_after_a_failed_upload() -> None:
    out = _run(
        """
fake.stt = "error";
const states = [];
const m = createMicController({
  composer: makeComposer(), base: "", wsId: "w",
  onState: (state) => states.push(state),
});
m.start(); await tick();
m.stop(false); await tick();
console.log(JSON.stringify({ states, recording: m.isRecording() }));
"""
    )
    assert out["states"] == ["recording", "transcribing", "idle"]
    assert out["recording"] is False


def test_on_state_returns_to_idle_when_a_teardown_aborts_the_upload() -> None:
    out = _run(
        """
fake.stt = "hang";
const states = [];
const m = createMicController({
  composer: makeComposer(), base: "", wsId: "w",
  onState: (state) => states.push(state),
});
m.start(); await tick();
m.stop(false); await tick();
const during = states.slice();
m.destroy(); await tick();
console.log(JSON.stringify({ during, states, recording: m.isRecording() }));
"""
    )
    assert out["during"] == ["recording", "transcribing"]
    assert out["states"] == ["recording", "transcribing", "idle"]
    assert out["recording"] is False


def test_start_records_and_is_a_noop_while_recording_busy_or_denied() -> None:
    out = _run(
        """
let busy = false;
const states = [];
const m = createMicController({
  composer: makeComposer(), base: "", wsId: "w",
  isBusy: () => busy,
  onState: (state) => states.push(state),
});
m.start(); await tick();
const first = [m.isRecording(), log.recorders.length, log.tracks.length];
m.start(); await tick();                // already recording: no second capture
const twice = [log.recorders.length, log.tracks.length];
m.stop(true); await tick();
busy = true;
m.start(); await tick();                // a busy pane cannot start
const whenBusy = [m.isRecording(), log.recorders.length];
busy = false;
fake.gum = "deny";
m.start(); await tick();                // the browser refuses the microphone
const denied = [m.isDenied(), log.toasts.length];
m.start(); await tick();                // ... and a block is not re-prompted
console.log(JSON.stringify({
  first, twice, whenBusy, denied, toasts: log.toasts,
  afterDenied: log.toasts.length, states,
}));
"""
    )
    assert out["first"] == [True, 1, 1]
    assert out["twice"] == [1, 1]
    assert out["whenBusy"] == [False, 1]
    assert out["denied"] == [True, 1]
    assert out["toasts"] == [["Microphone access was denied", "error"]]
    assert out["afterDenied"] == 1
    assert out["states"] == ["recording", "idle"]


def test_on_stream_hands_over_the_mic_stream_on_start_and_null_on_release() -> None:
    # The spectrum strip analyses the live microphone.  It gets the stream the
    # moment capture starts, and is told when the stream is released, so it never
    # reads a stream the mic no longer owns.
    out = _run(
        """
const seen = [];
const m = createMicController({
  composer: makeComposer(), base: "", wsId: "w",
  onStream: (s) => seen.push(s === null ? "null" : (s && s.getTracks ? "stream" : typeof s)),
});
m.start(); await tick();
const whileRecording = seen.slice();
m.stop(true); await tick();
console.log(JSON.stringify({ whileRecording, seen }));
"""
    )
    # Construction is not a change; capture hands over a stream; release says null.
    assert out["whileRecording"] == ["stream"]
    assert out["seen"] == ["stream", "null"]


def test_on_stream_is_not_called_for_a_denied_capture() -> None:
    # A stream that never opens must not be handed over: a denied start has no
    # microphone to analyse, so the strip must see nothing.
    out = _run(
        """
const seen = [];
const m = createMicController({
  composer: makeComposer(), base: "", wsId: "w",
  onStream: (s) => seen.push(s === null ? "null" : "stream"),
});
fake.gum = "deny";
m.start(); await tick();
console.log(JSON.stringify({ seen }));
"""
    )
    assert out["seen"] == []


# ---------------------------------------------------------------------------
# cancelUpload: a hands-free pane turning away from a clip that is on its way
# ---------------------------------------------------------------------------


def test_cancel_upload_abandons_a_clip_whose_upload_has_not_answered() -> None:
    """stop(true) only discards a clip that is still recording.  Once the
    recorder has stopped, the upload carried on and delivered the transcript."""
    out = _run(
        """
fake.stt = "hang";
const said = [], states = [];
const composer = makeComposer("typed earlier");
const m = createMicController({
  composer, base: "", wsId: "w",
  onTranscript: (text) => said.push(text),
  onState: (s) => states.push(s),
});
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();          // recorded, now uploading
const idleCall = m.cancelUpload !== undefined;
const cancelled = m.cancelUpload();
await tick();
console.log(JSON.stringify({
  idleCall, cancelled, said, states, toasts: log.toasts,
  aborted: log.fetches[0].signal.aborted, value: composer.inputEl.value,
  disabled: m.button.disabled, again: m.cancelUpload(),
}));
"""
    )
    assert out["idleCall"] is True
    assert out["cancelled"] is True
    assert out["aborted"] is True
    assert out["said"] == []
    # Abandoned on purpose: not a failure to report.
    assert out["toasts"] == []
    assert out["states"] == ["recording", "transcribing", "idle"]
    assert out["value"] == "typed earlier"
    assert out["disabled"] is False
    # Nothing is in flight any more.
    assert out["again"] is False


def test_cancel_upload_takes_back_what_the_clip_had_already_written() -> None:
    """The transcript streams into the composer as it arrives.  A spoken turn
    sends the whole composer, so half an abandoned sentence left there would
    go out with the next thing said."""
    out = _run(
        """
fake.stt = "held"; fake.chunks = ["hello ", "world"];
const said = [];
const composer = makeComposer("typed earlier  ");
const m = createMicController({ composer, base: "", wsId: "w", onTranscript: (t) => said.push(t) });
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();
fake.next(); await tick();               // the first delta lands
const partial = composer.inputEl.value;
const inputsBefore = composer.inputEl.inputs;
const cancelled = m.cancelUpload();
await tick();
fake.next(); await tick();               // nothing more may arrive
console.log(JSON.stringify({
  partial, cancelled, said, toasts: log.toasts, value: composer.inputEl.value,
  inputs: composer.inputEl.inputs - inputsBefore,
}));
"""
    )
    assert out["partial"] == "typed earlier hello "
    assert out["cancelled"] is True
    # Back to what the user had, trailing spaces included, and the composer's
    # listeners are told (auto-resize, send-enable).
    assert out["value"] == "typed earlier  "
    assert out["inputs"] == 1
    assert out["said"] == []
    assert out["toasts"] == []


def test_a_delta_already_read_when_the_clip_is_abandoned_is_not_written() -> None:
    out = _run(
        """
fake.stt = "held"; fake.chunks = ["hello ", "world"];
const said = [];
const composer = makeComposer("typed earlier");
const m = createMicController({ composer, base: "", wsId: "w", onTranscript: (t) => said.push(t) });
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();
fake.next(); await tick();
fake.next();                             // the second delta is read ...
m.cancelUpload();                        // ... and the clip abandoned before it is written
await tick();
console.log(JSON.stringify({ said, value: composer.inputEl.value, toasts: log.toasts }));
"""
    )
    assert out == {"said": [], "value": "typed earlier", "toasts": []}


def test_cancel_upload_leaves_a_composer_the_user_has_edited_since() -> None:
    out = _run(
        """
fake.stt = "held"; fake.chunks = ["hello ", "world"];
const composer = makeComposer("");
const m = createMicController({ composer, base: "", wsId: "w" });
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();
fake.next(); await tick();
composer.inputEl.value = "hello there, and";      // typed on from the partial text
m.cancelUpload();
await tick();
console.log(JSON.stringify({ value: composer.inputEl.value }));
"""
    )
    # The clip's text can no longer be told from the user's, so nothing is cut.
    assert out["value"] == "hello there, and"


def test_cancel_upload_does_nothing_to_a_clip_that_was_delivered() -> None:
    """The loop closes the mic window as it accepts a transcript, which is a
    cancel from inside the transcript hook.  The text has to stay: the pane
    sends what is in the composer."""
    out = _run(
        """
fake.chunks = ["hello ", "world"];
const seen = [];
const composer = makeComposer("typed earlier");
const m = createMicController({
  composer, base: "", wsId: "w",
  onTranscript: (text) => seen.push([text, m.cancelUpload(), composer.inputEl.value]),
});
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();
console.log(JSON.stringify({ seen, value: composer.inputEl.value, toasts: log.toasts }));
"""
    )
    assert out["seen"] == [["hello world", False, "typed earlier hello world"]]
    assert out["value"] == "typed earlier hello world"
    assert out["toasts"] == []


def test_discarding_a_recording_still_keeps_a_dictation_that_is_uploading() -> None:
    """Plain dictation is unchanged: stop(true) and the busy edge discard a
    recording, never the text of a clip already on its way to the composer."""
    out = _run(
        """
fake.stt = "held"; fake.chunks = ["hello ", "world"];
let busy = false;
const said = [];
const composer = makeComposer("");
const m = createMicController({
  composer, base: "", wsId: "w", isBusy: () => busy, onTranscript: (t) => said.push(t),
});
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();
m.stop(true);
busy = true; m.syncBusy();
fake.next(); await tick(); fake.next(); await tick(); fake.next(); await tick();
console.log(JSON.stringify({ said, value: composer.inputEl.value }));
"""
    )
    assert out["said"] == ["hello world"]
    assert out["value"] == "hello world"


# ---------------------------------------------------------------------------
# A button the pane uses as its own switch (keepPressable)
# ---------------------------------------------------------------------------


def test_a_switch_button_stays_pressable_while_a_clip_is_transcribed() -> None:
    """Hands-free voice mode uses the button as its mute switch.  The mic
    disabled it for the whole upload, so the user could not mute then."""
    out = _run(
        """
fake.stt = "hang";
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  keepPressable: () => true,
});
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();          // recorded, now uploading
const during = [m.button.disabled, m.button.classList.contains("is-busy")];
m.syncBusy();                            // an idle sync leaves it pressable
const synced = m.button.disabled;
m.cancelUpload(); await tick();
console.log(JSON.stringify({ during, synced,
  after: [m.button.disabled, m.button.classList.contains("is-busy")] }));
"""
    )
    # Still marked as transcribing, but not disabled.
    assert out["during"] == [False, True]
    assert out["synced"] is False
    assert out["after"] == [False, False]


def test_a_button_that_becomes_the_switch_mid_upload_is_pressable_at_the_next_sync() -> None:
    """Voice mode turned on while a dictated clip is still uploading."""
    out = _run(
        """
fake.stt = "hang";
let sw = false;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  keepPressable: () => sw,
});
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();
const dictating = m.button.disabled;
sw = true;
m.syncBusy();
console.log(JSON.stringify({ dictating, asSwitch: m.button.disabled }));
"""
    )
    assert out == {"dictating": True, "asSwitch": False}


def test_without_the_option_the_button_is_disabled_while_a_clip_is_transcribed() -> None:
    out = _run(
        """
fake.stt = "hang";
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w" });
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();
const during = m.button.disabled;
m.syncBusy();
console.log(JSON.stringify({ during, synced: m.button.disabled }));
"""
    )
    assert out == {"during": True, "synced": True}


def test_a_switch_button_stays_pressable_in_a_busy_pane_and_never_records_there() -> None:
    out = _run(
        """
let sw = true;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  isBusy: () => true,
  keepPressable: () => sw,
});
m.setAvailable(true);
m.syncBusy();
const asSwitch = m.button.disabled;
m.button.click(); await tick();          // nobody claimed the press: still busy
const recorded = m.isRecording();
sw = false;
m.syncBusy();
console.log(JSON.stringify({ asSwitch, recorded, plain: m.button.disabled }));
"""
    )
    assert out == {"asSwitch": False, "recorded": False, "plain": True}


def test_an_upload_that_settles_in_a_busy_pane_leaves_a_switch_pressable() -> None:
    out = _run(
        """
fake.stt = "hang";
let busy = false, sw = true;
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  isBusy: () => busy,
  keepPressable: () => sw,
});
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();
busy = true;
m.cancelUpload(); await tick();
const asSwitch = m.button.disabled;
sw = false;
m.syncBusy();
console.log(JSON.stringify({ asSwitch, plain: m.button.disabled }));
"""
    )
    assert out == {"asSwitch": False, "plain": True}


def test_a_blocked_microphone_is_not_a_switch() -> None:
    out = _run(
        """
fake.gum = "deny";
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  keepPressable: () => true,
});
m.setAvailable(true);
m.button.click(); await tick();
m.syncBusy();
console.log(JSON.stringify({ denied: m.isDenied(), disabled: m.button.disabled }));
"""
    )
    assert out == {"denied": True, "disabled": True}


# ---------------------------------------------------------------------------
# An abandoned upload that ends late
# ---------------------------------------------------------------------------

# authFetch sits out a Retry-After, or a sign-in refresh, without looking at
# the abort signal, so an abandoned upload ends only when that wait is over.
# wake() ends it; every later upload answers as `fake` says.
_FIRST_UPLOAD_WAITS = """
const answer = authFetch;
let wake = null;
authFetch = (url, opts) => {
  if (wake || url.indexOf("/speech-to-text/") === -1) return answer(url, opts);
  return new Promise((_res, rej) => { wake = () => rej(new Error("aborted")); });
};
fake.stt = "held"; fake.chunks = ["second clip"];
const said = [], states = [];
const composer = makeComposer();
const m = createMicController({
  composer, base: "", wsId: "w",
  onTranscript: (t) => said.push(t), onState: (s) => states.push(s),
});
m.setAvailable(true);
const look = () => ({ busy: m.button.classList.contains("is-busy"), disabled: m.button.disabled });
const clip = async () => { m.start(); await tick(); m.stop(false); await tick(); };
"""


def test_a_switch_that_turns_back_into_the_button_waits_for_the_dictation() -> None:
    """Voice turned on and off again while a dictation was being transcribed left
    the button free: a second dictation mixed its words into the first."""
    out = _run(
        """
fake.stt = "held"; fake.chunks = ["words"];
let sw = false;
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w", keepPressable: () => sw });
m.setAvailable(true);
m.button.click(); await tick();
m.button.click(); await tick();          // dictated, now uploading
const off = [m.button.disabled];
for (sw of [true, false]) { m.syncBusy(); off.push(m.button.disabled); }
fake.next(); await tick(); fake.next(); await tick();
console.log(JSON.stringify([...off, m.button.disabled]));
"""
    )
    assert out == [True, False, True, False]


def test_an_abandoned_upload_that_ends_late_leaves_the_newer_clip_alone() -> None:
    """Its end reported `idle` while the newer clip was still being transcribed,
    so a hands-free pane opened the mic again under it."""
    out = _run(
        _FIRST_UPLOAD_WAITS
        + """
await clip();
m.cancelUpload(); await tick();
await clip();                            // the second clip is uploading
const uploading = states.length;
wake(); await tick();                    // only now does the first one end
const meanwhile = { states: states.slice(uploading), ...look() };
fake.next(); await tick(); fake.next(); await tick();
console.log(JSON.stringify({ meanwhile, said, states, after: look(), value: composer.inputEl.value }));
"""
    )
    assert out["meanwhile"] == {"states": [], "busy": True, "disabled": True}
    assert out["states"] == ["recording", "transcribing", "recording", "transcribing", "idle"]
    assert out["said"] == ["second clip"] and out["value"] == "second clip"
    assert out["after"] == {"busy": False, "disabled": False}


def test_an_abandoned_upload_that_ends_late_and_alone_frees_the_button_at_once() -> None:
    """Nobody waits for its words any more, so the next dictation need not either."""
    out = _run(
        _FIRST_UPLOAD_WAITS
        + """
await clip();
m.cancelUpload(); await tick();
const waiting = { last: states[states.length - 1], ...look() };
wake(); await tick();
console.log(JSON.stringify({ waiting, states, after: look() }));
"""
    )
    assert out["waiting"] == {"last": "transcribing", "busy": False, "disabled": False}
    assert out["states"] == ["recording", "transcribing", "idle"]
    assert out["after"] == {"busy": False, "disabled": False}


def test_a_recording_that_closes_late_reports_nothing_over_the_next_one() -> None:
    out = _run(
        """
const states = [];
const m = createMicController({ composer: makeComposer(), base: "", wsId: "w", onState: (s) => states.push(s) });
m.start(); await tick();
const old = log.recorders[0], close = old.stop.bind(old);
old.stop = () => { old.state = "inactive"; };    // it closes later
m.stop(true); m.stop(true);                      // given up; a busy pane says so twice
m.start(); await tick();                         // the next recording has begun
close(); await tick();                           // ... and only now the old one has closed
const late = states.slice();
m.stop(false); await tick();
console.log(JSON.stringify({ late, states }));
"""
    )
    assert out == {"late": ["recording"], "states": ["recording", "transcribing", "idle"]}


def test_a_transcript_that_a_newer_recording_overtook_is_not_handed_over() -> None:
    """A dictation still being transcribed when Voice mode opened the mic was sent as a
    turn when it arrived, and the sentence being spoken at that moment was lost."""
    out = _run(
        """
fake.stt = "held"; fake.chunks = ["dictated"];
const said = [];
const composer = makeComposer();
const m = createMicController({ composer, base: "", wsId: "w", onTranscript: (t) => said.push(t) });
m.setAvailable(true);
const arrive = async (feed) => { feed(); await tick(); feed(); await tick(); };
m.start(); await tick(); m.stop(false); await tick();
const dictation = fake.next;
m.start(); await tick();                         // the mode opens the mic
await arrive(dictation);
const early = [composer.inputEl.value, said.length, m.isRecording()];
fake.chunks = ["spoken"];
m.stop(false); await tick(); await arrive(fake.next);
console.log(JSON.stringify({ early, said, box: composer.inputEl.value }));
"""
    )
    assert out == {"early": ["dictated", 0, True], "said": ["spoken"], "box": "dictated spoken"}


def test_the_button_stays_off_until_every_clip_on_its_way_has_arrived() -> None:
    """Whichever upload ended first gave the button back.  With a dictation still
    being transcribed behind a clip of Voice mode, the next one could start and mix
    its words into the first."""
    out = _run(
        """
fake.stt = "held"; fake.chunks = ["words"];
const composer = makeComposer();
let busy = false;
const m = createMicController({ composer, base: "", wsId: "w", isBusy: () => busy });
m.setAvailable(true);
const look = () => [m.button.classList.contains("is-busy"), m.button.disabled];
const clip = async () => { m.start(); await tick(); m.stop(false); await tick(); return fake.next; };
const arrive = async (feed) => { feed(); await tick(); feed(); await tick(); };
const first = await clip(), second = await clip();
const seen = { both: look() };
await arrive(second);
seen.one = look();
busy = true; m.syncBusy(); busy = false; m.syncBusy();   // a turn in between changes nothing
seen.afterATurn = look();
await arrive(first);
seen.none = look();
console.log(JSON.stringify(seen));
"""
    )
    off = [True, True]
    assert out == {"both": off, "one": off, "afterATurn": off, "none": [False, False]}
