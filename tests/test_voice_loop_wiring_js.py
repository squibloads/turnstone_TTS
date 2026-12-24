"""Voice mode wiring in the coordinator pane (``coordinator.js``).

The shipped voice-mode functions are sliced out of ``createCoordinatorPane``
and run in node against the real ``voice_loop.js``, a fake microphone
controller that exposes the two hooks the pane passes in, and a controllable
TTS player, so these tests cover the offer gate (roles, setting, persona), the
transcript -> send path, the run's ``done`` -> loop path and teardown.
The state machine itself is covered by ``test_voice_loop_js``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from tests._js_harness_helpers import (
    demodulize,
    extract_braced,
    node_skip,
    run_node_source,
    strip_js_comments,
)
from tests._tts_js_stubs import TREE_DOM

pytestmark = node_skip

_STATIC = Path(__file__).resolve().parents[1] / "turnstone"
_COORD = (_STATIC / "console/static/coordinator/coordinator.js").read_text(encoding="utf-8")
_LOOP = demodulize(_STATIC / "shared_static/voice_loop.js")


def _fn(sig: str) -> str:
    """The shipped function, or a throwing stub when the source lacks it, so a
    test against code that predates the wiring fails on its assertions."""
    if sig not in _COORD:
        name = sig.split("(")[0].split()[-1]
        return f"function {name}() {{ throw new Error('missing {name}'); }}"
    return extract_braced(_COORD, sig)


def _decl(pattern: str, fallback: str) -> str:
    """One shipped declaration, or a stand-in that makes the missing wiring
    fail the test rather than the harness."""
    m = re.search(pattern, _COORD)
    return m.group(0) if m else fallback


_COORD_FNS = "\n".join(
    _fn(sig)
    for sig in (
        "  function _applyVoiceRoles(roles) {",
        "  function _buildVoiceControls() {",
        "  function _voiceHooksReady() {",
        "  function _voicePlayerSupportsDone() {",
        "  function _voiceNoDone() {",
        "  function _readVoiceModeEnabled() {",
        "  function _readVoicePersona() {",
        "  function _voiceSetStatus(state) {",
        "  function _voiceShow(on) {",
        "  function _voiceCreateLoop() {",
        "  function _sendVoiceText(text) {",
        "  function _voiceTurnOn() {",
        "  function _voiceTurnOff() {",
        "  function _voiceToggle() {",
        "  function _voiceMicToggle() {",
        "  function _voicePaintMute() {",
        "  function _voiceNoDetector() {",
        "  function _voiceGiveBack() {",
        "  function _voiceTakenOver() {",
        "  function _voiceOtherRun() {",
        "  function _voiceHearOther(playing) {",
        "  function _voiceHearMics() {",
        "  function _voiceMicClosed() {",
        "  function _voiceRefresh() {",
        "  function _voiceSetup() {",
        "  function _voiceReportDone(result, run) {",
        "  function _watchVoiceRun(run, replyEl) {",
        "  function _voiceSpeakAwaiting() {",
        "  function _voicePlayFinished(replyEl) {",
        "  function _playReply(el, btn) {",
        "  function _refreshRetryButton() {",
        "  function _feedTtsStream(text) {",
        "  function _endTtsStream() {",
        "  function _cancelTtsStream() {",
        "  function setBusy(b, source) {",
        "  function destroy() {",
    )
)

# The pane's own voice-mode state, extracted so a removed declaration fails the
# harness rather than resolving to an accidental global.
_VOICE_STATE = "\n".join(
    (
        _decl(r"let voiceLoop = [^;]*;", "let voiceLoop = undefined;"),
        _decl(r"let voiceModeOn = [^;]*;", "let voiceModeOn = undefined;"),
        _decl(r"let voiceOffer = [^;]*;", "let voiceOffer = undefined;"),
        _decl(r"let voiceSetup = [^;]*;", "let voiceSetup = undefined;"),
        _decl(r"let voiceDoneProbe = [^;]*;", "let voiceDoneProbe = undefined;"),
        _decl(r"let voiceAutoStop = [^;]*;", "let voiceAutoStop = undefined;"),
        _decl(r"let voiceIdleMuteSeconds = [^;]*;", "let voiceIdleMuteSeconds = undefined;"),
        _decl(r"let voiceLaunch = [^;]*;", "let voiceLaunch = undefined;"),
        _decl(r"let voiceRelease = [^;]*;", "let voiceRelease = undefined;"),
        _decl(r"let voiceUnwatch = [^;]*;", "let voiceUnwatch = undefined;"),
        _decl(
            r"const voiceControls = _buildVoiceControls\(\);",
            "const voiceControls = { button: new El('button'), status: new El('div') };",
        ),
        _decl(r"const voiceBtn = voiceControls\.button;", "const voiceBtn = voiceControls.button;"),
        _decl(
            r"const voiceStatusEl = voiceControls\.status;",
            "const voiceStatusEl = voiceControls.status;",
        ),
    )
)

# The mic declaration is the shipped one, evaluated against a factory that
# records the options and exposes the two hooks as callable methods.
_MIC_DECL = _decl(
    r"const mic = createMicController\(\{[\s\S]*?\}\);",
    "const mic = { setAvailable() { throw new Error('missing mic'); }, button: null };",
)

_STATE = """
const messagesEl = new El("div");
document.documentElement.appendChild(messagesEl);
let wsId = "coord-1", busy = false, busySource = null;
let currentReasoningEl = null, currentReasoningBuf = "";
const reasoningActivity = { finish() {} };
const queue = { onIdleEdge() {} };
function reconcileSendBlock() {}
function _addTtsActions() {
  // What the real helper does for a settled reply: a speaker on its bubble,
  // but only when there is speakable text (a code-only reply gets none).
  if (!voiceRoles.tts) return;
  for (const el of messagesEl.querySelectorAll(".msg.assistant")) {
    if (el === currentAssistantEl) continue;
    if (el.querySelector(".msg-tts-btn")) continue;
    const b = el.querySelector(".msg-body");
    if (!b || !b.textContent.trim()) continue;
    const btn = new El("button"); btn.className = "msg-tts-btn"; el.appendChild(btn);
  }
}
// The settle edge the SSE router and the history render both land on.
function finishAssistantStream() {
  currentAssistantEl = null;
  currentAssistantBuf = "";
  _refreshRetryButton();
}
let currentAssistantBuf = "";
function _addRetryAction(el) {}
let voiceRoles = { stt: false, tts: false };
let ttsStream = null;
let currentAssistantEl = null;
let voiceAwaitingReply = null;
let ttsManualRun = null;
const ttsLog = { streams: [], plays: [], stops: 0 };
const tick = async () => { for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r)); };
function makeRun() {
  let resolve = null;
  let reject = null;
  const run = {
    pushed: [], ended: false, cancelled: false, el: null, heard: [],
    push(text) { this.pushed.push(text); },
    end() { this.ended = true; },
    cancel() { this.cancelled = true; },
    done: new Promise((res, rej) => { resolve = res; reject = rej; }),
    resolve: (value) => resolve(value),
    reject: (value) => reject(value),
  };
  return run;
}
"""

# The composer stand-in: the pane reads .value, writes it, and coordSend clears
# it — the same contract the real Composer offers.
_COMPOSER = """
const composer = {
  value: "", el: new El("div"),
  actionsRowEl: new El("div"), sendBtn: new El("button"),
  setBusy() {}, setSendBlocked() {},
};
composer.actionsRowEl.appendChild(composer.sendBtn);
composer.el.appendChild(composer.actionsRowEl);
"""

_FAKES = """
function createMicController(opts) {
  return {
    button: new El("button"), opts,
    started: 0, stopped: 0, cancelled: 0, finished: 0, synced: [], recording: false, heard: false,
    isRecording() { return this.recording; },
    start() { this.started++; },
    // The real controller hands the clip over only if speech was heard in it.
    finish() { this.finished++; return this.heard; },
    stop(discard) { this.stopped++; this.lastDiscard = discard; },
    isDenied() { return !!this.denied; },
    cancelUpload() { this.cancelled++; return true; },
    // What the real controller reads on every sync: the pane's isBusy.
    syncBusy() { this.synced.push(!!opts.isBusy()); },
    setAvailable() {}, destroy() { this.destroyed = true; },
  };
}
let autoStop = true;            // audio.stt_auto_stop on the same probe
let voiceSetting = true;          // audio.voice_mode_enabled on the STT config probe
let personaRows = [];             // GET /v1/api/workstreams rows
let probeDown = false;            // a failed settings probe must default to on
let idleMuteSeconds = 60;         // audio.voice_idle_mute_seconds on the same probe
const launched = new Set();       // sessions the launcher started in this page
window.TS_APP = {
  takeVoiceLaunch(id) { const was = launched.has(id); launched.delete(id); return was; },
};
// Timers the pane hands the loop: recorded, never run by themselves.
const loopTimers = [];
const realSetTimeout = setTimeout;
globalThis.setTimeout = (fn, ms) => {
  if (ms >= 1000) { const t = { fn, ms, cleared: false }; loopTimers.push(t); return t; }
  return realSetTimeout(fn, ms);
};
const realClearTimeout = clearTimeout;
globalThis.clearTimeout = (t) => {
  if (t && typeof t === "object" && "cleared" in t) { t.cleared = true; return; }
  realClearTimeout(t);
};
function authFetch(url) {
  if (url === "/v1/api/stt/config") {
    if (probeDown) return Promise.reject(new Error("down"));
    return Promise.resolve({ ok: true, json: async () => ({ auto_stop: autoStop, voice_mode_enabled: voiceSetting, voice_idle_mute_seconds: idleMuteSeconds }) });
  }
  if (url === "/v1/api/workstreams") {
    return Promise.resolve({ ok: true, json: async () => ({ workstreams: personaRows }) });
  }
  return Promise.resolve({ ok: false, json: async () => ({}) });
}
// The send path the loop calls.  coordSend clears the composer on acceptance
// and flips busy; `sendRefused` reproduces the paths that leave both alone.
const sent = [];
let sendRefused = false;
function coordSend() {
  const text = composer.value.trim();
  if (!text) return false;
  if (sendRefused) return false;
  sent.push(text);
  composer.value = "";
  setBusy(true, "optimistic");
  return false;
}
// The spectrum strip has its own suite (test_voice_viz_wiring_js); here it is a
// no-op apart from the turn handoff, which is recorded for the pending tests.
const vizLog = { pending: [] };
const voiceViz = { show() {}, hide() {}, detach() {}, attachStream() {}, attachAudio() {}, setSpeaker() {}, setPending(on) { vizLog.pending.push(on); }, resumeFromGesture() { return Promise.resolve(); } };
const ttsPlayer = {
  stream() { const r = makeRun(); ttsLog.streams.push(r); return r; },
  play(el, btn) { const r = makeRun(); r.el = el; r.btn = btn; ttsLog.plays.push(r); return r; },
  stop() { ttsLog.stops++; },
};
// tts_player.js's page-level calls: the run playing now, and the panes told
// of every run.  otherPlays() is another session's player starting one, with
// the module's record: `over` settles after the page has forgotten the run.
const pageRuns = { watchers: new Set(), playing: null };
function watchTtsRuns(fn) { pageRuns.watchers.add(fn); return () => pageRuns.watchers.delete(fn); }
function playingTtsRun() { return pageRuns.playing; }
function otherPlays(player) {
  const run = makeRun();
  const entry = { run, player: player || { other: true }, over: null };
  pageRuns.playing = entry;
  entry.over = run.done.then((result) => {
    if (pageRuns.playing === entry) pageRuns.playing = null;
    return result;
  });
  for (const w of [...pageRuns.watchers]) w(entry);
  return run;
}
// stt_mic.js's page-level calls: whether a microphone other than the pane's
// own is open, and the panes told of every change.  pageMic() is one opening
// or closing; OTHER_MIC is another session's.
const pageMics = { watchers: new Set(), open: new Set() };
const OTHER_MIC = {};
function watchMics(fn) { pageMics.watchers.add(fn); return () => pageMics.watchers.delete(fn); }
function otherMicOpen(own) { return [...pageMics.open].some((m) => m !== own); }
function pageMic(which, on) {
  if (on) pageMics.open.add(which); else pageMics.open.delete(which);
  for (const w of [...pageMics.watchers]) w();
}
const sync = { destroy() {} }, rootListeners = { abort() {} };
function stopTurnActivity() {}
let tasksRefreshTimer = null, liveBadgeFlushTimer = null, pruneTimer = null,
  unmountTranscriptPresentation = null;
const _childObserver = null, unregisterTranscriptScroller = () => {};
const scrollFollow = { destroy() {} };
"""

_PRELUDE = "\n".join(
    (
        TREE_DOM,
        _LOOP,
        _STATE,
        _COMPOSER,
        _FAKES,
        _MIC_DECL,
        _VOICE_STATE,
        _COORD_FNS,
    )
)


def _run(body: str, extra: str = "") -> Any:
    src = (
        _PRELUDE
        + extra
        + f"\n(async () => {{\n{body}\n}})().catch((e) => {{ console.error(e); process.exit(1); }});"
    )
    r = run_node_source(src)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def _show() -> str:
    return 'const shown = () => [voiceBtn.style.display, voiceBtn.attrs["aria-pressed"]];'


def _settle() -> str:
    # The settings + persona probes are two awaits deep; six turns is ample.
    return "await tick(); await tick();"


def test_the_button_appears_only_with_both_roles_and_the_setting_on() -> None:
    out = _run(
        _show()
        + """
voiceSetting = true; personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: false });     // dictation alone does not offer hands-free
"""
        + _settle()
        + """
const sttOnly = shown();
_applyVoiceRoles({ stt: false, tts: true });     // read-aloud alone is not a conversation
"""
        + _settle()
        + """
const ttsOnly = shown();
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const both = shown();
console.log(JSON.stringify({ sttOnly, ttsOnly, both, micAvailable: mic.opts.onTranscript !== undefined }));
"""
    )
    assert out["sttOnly"][0] == "none" and out["ttsOnly"][0] == "none"
    assert out["both"][0] == ""


def test_the_setting_being_off_hides_the_button_even_with_both_roles() -> None:
    out = _run(
        _show()
        + """
voiceSetting = false;
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
console.log(JSON.stringify({ shown: shown(), state: voiceLoop && voiceLoop.state }));
"""
    )
    assert out["shown"] == ["none", "false"]
    assert out["state"] is None  # the mode never started


def test_an_open_pane_reads_the_setting_once() -> None:
    """docs/voice.md: a pane reads audio.voice_mode_enabled when it opens.
    Turning the setting off afterwards reaches panes opened later, not this
    one, even when the roles resolve again."""
    out = _run(
        _show()
        + """
voiceSetting = true;
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const before = shown();
voiceSetting = false;                                // the operator turns it off
_applyVoiceRoles({ stt: true, tts: true });          // the roles resolve again
"""
        + _settle()
        + """
console.log(JSON.stringify({ before, after: shown() }));
"""
    )
    assert out["before"] == ["", "false"]
    assert out["after"] == ["", "false"]


def test_a_mode_that_is_on_outlives_the_setting_until_the_pane_is_rebuilt() -> None:
    """docs/voice.md: turning the setting off does not reach an open pane, a
    mode that is on included.  A controller built afresh (a reopened pane, or
    one reconnected after its session dropped) has no setup behind it and
    reads the setting again."""
    out = _run(
        _show()
        + """
voiceSetting = true;
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
_voiceToggle();                                      // the user turns Voice on
voiceSetting = false;                                // the operator turns it off
_applyVoiceRoles({ stt: true, tts: true });          // the roles resolve again
"""
        + _settle()
        + """
const open = { shown: shown(), mode: voiceModeOn };
// Where a fresh controller starts: destroy() ended the mode, and the new
// closure has no setup yet.
_voiceTurnOff();
voiceSetup = null;
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
console.log(JSON.stringify({ open, rebuilt: { shown: shown()[0], mode: voiceModeOn } }));
"""
    )
    assert out["open"] == {"shown": ["", "true"], "mode": True}
    assert out["rebuilt"] == {"shown": "none", "mode": False}


def test_a_failed_settings_probe_defaults_to_offering_the_button() -> None:
    """Missing field or a dead probe = the registry default, which is on."""
    out = _run(
        _show()
        + """
probeDown = true;
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
console.log(JSON.stringify({ shown: shown() }));
"""
    )
    assert out["shown"] == ["", "false"]  # offered, but the persona is not voice


def test_a_voice_persona_starts_listening_and_another_persona_does_not() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
voiceSetting = true;
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const voice = { state: voiceLoop.state, started: mic.started, pressed: voiceBtn.attrs["aria-pressed"] };
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
voiceSetup = null; voiceLoop = null; voiceDoneProbe = null; ttsStream = null;
voiceModeOn = false;
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const other = { offered: voiceBtn.style.display, started: mic.started, mode: voiceModeOn };
console.log(JSON.stringify({ voice, other }));
"""
    )
    assert out["voice"] == {"state": "listening", "started": 1, "pressed": "true"}
    assert out["other"] == {"offered": "", "started": 1, "mode": False}


def test_one_click_toggles_exactly_once() -> None:
    """A listener bound twice would flip on and straight back off."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const clicks = voiceBtn.l.click.length;
voiceBtn.click();
const on = [voiceModeOn, voiceLoop.state, mic.started];
voiceBtn.click();
const off = [voiceModeOn, mic.stopped, voiceLoop.state];
console.log(JSON.stringify({ clicks, on, off }));
"""
    )
    assert out["clicks"] == 1
    assert out["on"] == [True, "listening", 1]
    assert out["off"] == [False, 1, "off"]


def test_a_transcript_calls_the_send_path_with_the_composer_text() -> None:
    """stt_mic already wrote the transcript into the composer: the pane sends
    that text and must not append it a second time."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
composer.value = "what needs my attention";     // the mic's insertion
mic.opts.onTranscript("what needs my attention");
const afterSend = { sent: sent.slice(), busy, loop: voiceLoop.state, cancelled: mic.lastDiscard };
console.log(JSON.stringify(afterSend));
"""
    )
    assert out["sent"] == ["what needs my attention"]
    assert out["busy"] is True
    assert out["loop"] == "thinking"
    # Leaving listening stops (discards) the mic rather than sending a clip.
    assert out["cancelled"] is True


def test_a_second_insertion_is_not_appended_by_the_pane() -> None:
    """A pane that appended `text` would send "x x" when the mic already
    inserted it; the send path sees the composer text only."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
composer.value = "hello there";
mic.opts.onTranscript("hello there");
console.log(JSON.stringify({ sent, composerAfter: composer.value }));
"""
    )
    assert out["sent"] == ["hello there"]
    assert out["composerAfter"] == ""


def test_a_refused_send_does_not_leave_the_loop_waiting() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
composer.value = "hello";
sendRefused = true;
mic.opts.onTranscript("hello");
const state = voiceLoop.state;
console.log(JSON.stringify({ state, sent }));
"""
    )
    assert out["sent"] == []
    assert out["state"] == "listening"


def test_busy_edges_reach_the_loop_and_close_the_mic() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const listening = voiceLoop.state;
setBusy(true);                                  // a typed turn starts: mic closes
const during = { state: voiceLoop.state, stopped: mic.stopped };
setBusy(false);                                 // no reply run: straight back to listening
const after = voiceLoop.state;
console.log(JSON.stringify({ listening, during, after, started: mic.started }));
"""
    )
    assert out["listening"] == "listening"
    assert out["during"] == {"state": "thinking", "stopped": 1}
    assert out["after"] == "listening"
    assert out["started"] == 2


def test_the_run_done_returns_the_loop_to_listening_after_the_turn_settles() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");                 // thinking, busy=true
_feedTtsStream("the reply ");
const run = ttsLog.streams[0];
const speaking = voiceLoop.state;
run.resolve({ reason: "finished", heard: ["the reply"] });
await tick();
const whileBusy = voiceLoop.state;
setBusy(false);
console.log(JSON.stringify({ speaking, whileBusy, after: voiceLoop.state }));
"""
    )
    assert out["speaking"] == "speaking"
    assert out["whileBusy"] == "speaking"
    assert out["after"] == "listening"


def test_a_stream_run_without_done_stands_voice_mode_down() -> None:
    """An older player's run cannot report its end.  Parking the loop in
    `speaking` would leave the mic closed for good, so the mode stands down."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const run = { push() {}, end() {}, cancel() {} };   // no done
_watchVoiceRun(run, null);
console.log(JSON.stringify({
  mode: voiceModeOn, shown: voiceBtn.style.display,
  stopped: mic.stopped, state: voiceLoop && voiceLoop.state,
}));
"""
    )
    assert out["mode"] is False
    assert out["shown"] == "none"
    assert out["stopped"] >= 1  # the mic was closed with the mode
    assert out["state"] == "off"


def test_the_delta_that_starts_a_run_without_done_is_dropped_not_thrown() -> None:
    """The stand-down for a run with no `done` cancels the stream it was just
    handed.  The content delta that started the run has to stop there: fed into
    the cleared handle it threw in the middle of rendering the reply."""
    out = _run(
        """
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
if (!voiceModeOn) _voiceToggle();                    // the user's click
const made = [];
ttsPlayer.stream = () => {
  const r = {                                        // no done
    pushed: [], cancelled: false,
    push(text) { this.pushed.push(text); }, end() {}, cancel() { this.cancelled = true; },
  };
  made.push(r);
  return r;
};
const wasOn = voiceModeOn;
let threw = null;
try { _feedTtsStream("Hello there."); } catch (e) { threw = String(e); }
console.log(JSON.stringify({
  wasOn, threw, mode: voiceModeOn, cleared: ttsStream === null,
  runs: made.length, pushed: made.length ? made[0].pushed.length : -1,
  cancelled: made.length ? made[0].cancelled : null,
}));
"""
    )
    assert out["wasOn"] is True
    assert out["threw"] is None
    assert out["mode"] is False  # stood down, as for any run that cannot report its end
    assert out["cleared"] is True
    assert out["runs"] == 1
    assert out["pushed"] == 0
    assert out["cancelled"] is True


def test_a_stream_run_with_empty_heard_plays_the_finished_reply() -> None:
    """audio.tts_stream is off, so the stream run drops its text.  Voice mode
    must still speak: the settled reply goes through the speaker path."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const el = new El("div"); el.className = "msg assistant";
const body = new El("div"); body.className = "msg-body"; el.appendChild(body);
const btn = new El("button"); btn.className = "msg-tts-btn"; el.appendChild(btn);
messagesEl.appendChild(el);
currentAssistantEl = el;                        // the bubble the reply is arriving in
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("the reply ");
const streamRun = ttsLog.streams[0];
streamRun.resolve({ reason: "finished", heard: [] });   // the gate was off
await tick();
const beforeSettle = ttsLog.plays.length;      // still streaming: no speaker yet
finishAssistantStream();                       // stream_end -> _refreshRetryButton
const played = ttsLog.plays.length;
const stillSpeaking = voiceLoop.state;
ttsLog.plays[0].resolve({ reason: "finished", heard: ["the reply"] });
await tick();
setBusy(false);
console.log(JSON.stringify({ beforeSettle, played, stillSpeaking, after: voiceLoop.state }));
"""
    )
    assert out["beforeSettle"] == 0
    assert out["played"] == 1
    assert out["stillSpeaking"] == "speaking"
    assert out["after"] == "listening"


def test_a_cancelled_playback_returns_to_listening_not_off() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("the reply ");
ttsLog.streams[0].resolve({ reason: "cancelled", heard: [] });
await tick();
setBusy(false);
console.log(JSON.stringify({ mode: voiceModeOn, state: voiceLoop.state }));
"""
    )
    assert out["mode"] is True
    assert out["state"] == "listening"


# --- the spectrum strip's turn handoff -------------------------------------


def test_a_sent_spoken_turn_starts_the_pending_handoff() -> None:
    # The strip warms to the AI colour from the moment the heard text is
    # submitted, before any reply audio exists to read.
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
console.log(JSON.stringify({
  pending: vizLog.pending.slice(-1), state: voiceLoop.state, busy,
}));
"""
    )
    assert out["pending"] == [True]
    assert out["state"] == "thinking"
    assert out["busy"] is True


def test_the_first_reply_audio_ends_the_pending_handoff() -> None:
    # Reply playback starts the moment its run is created and told to speak;
    # the strip must already be in the accent then, not fade behind the voice.
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
const beforeReply = vizLog.pending.slice(-1);
_feedTtsStream("the reply ");
console.log(JSON.stringify({
  beforeReply, afterReply: vizLog.pending.slice(-1), state: voiceLoop.state,
}));
"""
    )
    assert out["beforeReply"] == [True]
    assert out["afterReply"] == [False]
    assert out["state"] == "speaking"


def test_a_turn_that_ends_without_a_reply_clears_the_pending_handoff() -> None:
    # A reply with nothing to say, a server error or a cancel before any audio
    # is the end of the wait; the strip must not stay warmed for a reply that
    # will never play.
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
const during = vizLog.pending.slice(-1);
setBusy(false);                            // idle edge, no reply run was made
console.log(JSON.stringify({ during, after: vizLog.pending.slice(-1), state: voiceLoop.state }));
"""
    )
    assert out["during"] == [True]
    assert out["after"] == [False]
    assert out["state"] == "listening"


def test_a_typed_turn_does_not_start_the_strip_handoff() -> None:
    # Only a heard transcript is the voice loop's turn.  Busy edges from a
    # typed message must not warm the strip.
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const before = vizLog.pending.length;
setBusy(true);
const started = vizLog.pending.slice(before).includes(true);
setBusy(false);
console.log(JSON.stringify({ started, state: voiceLoop.state }));
"""
    )
    assert out["started"] is False
    assert out["state"] == "listening"


def test_turning_voice_mode_off_clears_the_pending_handoff() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
const during = vizLog.pending.slice(-1);
voiceBtn.click();                          // voice mode off
console.log(JSON.stringify({ during, after: vizLog.pending.slice(-1), state: voiceLoop.state }));
"""
    )
    assert out["during"] == [True]
    assert out["after"] == [False]
    assert out["state"] == "off"


def test_leaving_the_pane_disables_the_loop_and_closes_the_mic() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const before = { mode: voiceModeOn, state: voiceLoop.state };
destroy();
console.log(JSON.stringify({
  before, mode: voiceModeOn, state: voiceLoop.state, stopped: mic.stopped,
  micDestroyed: !!mic.destroyed, detached: voiceBtn.parentNode === null,
}));
"""
    )
    assert out["before"] == {"mode": True, "state": "listening"}
    assert out["mode"] is False and out["state"] == "off"
    assert out["stopped"] >= 1
    assert out["micDestroyed"] is True and out["detached"] is True


# ---------------------------------------------------------------------------
# Source pins — wiring whose surroundings are not worth faking
# ---------------------------------------------------------------------------


def _body(sig: str) -> str:
    assert sig in _COORD, f"{sig!r} not found in coordinator.js"
    return strip_js_comments(extract_braced(_COORD, sig))


def test_the_mic_receives_both_hooks_and_routes_them_to_the_loop() -> None:
    decl = _decl(r"const mic = createMicController\(\{[\s\S]*?\}\);", "")
    assert "onTranscript:" in decl and "onState:" in decl
    assert "voiceLoop.onTranscript(text)" in strip_js_comments(decl)
    assert "voiceLoop.onMicState(state)" in strip_js_comments(decl)


def test_the_stream_run_is_started_only_in_voice_mode() -> None:
    feed = _body("  function _feedTtsStream(text) {")
    assert "voiceModeOn" in feed
    assert "ttsPlayer.stream({ voice: true })" in feed
    # Every stream run is watched for its done promise and tells the loop the
    # reply's speech has begun.
    assert "_watchVoiceRun(" in feed
    # The run is named, so the loop can tell its end from an earlier run's.
    assert "onReplyStarted(ttsStream)" in feed


def test_destroy_disables_voice_mode_before_releasing_the_mic() -> None:
    body = _body("  function destroy() {")
    assert body.index("voiceLoop.disable()") < body.index("mic.destroy()")
    assert "voiceModeOn = false" in body


def test_the_setting_comes_from_the_stt_config_route() -> None:
    body = _body("  function _readVoiceModeEnabled() {")
    assert '"/v1/api/stt/config"' in body
    assert "voice_mode_enabled" in body


def test_the_persona_comes_from_the_workstream_list() -> None:
    body = _body("  function _readVoicePersona() {")
    assert '"/v1/api/workstreams"' in body
    assert 'persona === "voice"' in body


def test_a_turn_running_at_open_keeps_the_mic_shut_until_it_settles() -> None:
    """The pane reports "busy" to the loop, so a session opened mid-turn does
    not call mic.start() until the coordinator goes idle."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
busy = true;                                   // another tab's turn is running
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const opened = { state: voiceLoop.state, started: mic.started, mode: voiceModeOn };
setBusy(false);                                // the idle edge fulfils the entry
const afterIdle = mic.started;
setBusy(false);
console.log(JSON.stringify({ opened, afterIdle, afterRepeat: mic.started }));
"""
    )
    # The loop is told about the running turn, so it waits in `thinking`.
    assert out["opened"] == {"state": "thinking", "started": 0, "mode": True}
    assert out["afterIdle"] == 1
    assert out["afterRepeat"] == 1


def test_an_empty_reply_ends_in_listening_instead_of_looping() -> None:
    """A reply with no speakable text (empty, or only a code block) produces a
    stream run with no audio.  The fallback is spent once, then the turn ends:
    it must not bounce between the stream path and the settle edge."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const el = new El("div"); el.className = "msg assistant";
const body = new El("div"); body.className = "msg-body"; el.appendChild(body);
const pre = new El("pre"); body.appendChild(pre);          // code only: nothing to say
messagesEl.appendChild(el);
currentAssistantEl = el;
composer.value = "show me the diff";
mic.opts.onTranscript("show me the diff");
_feedTtsStream("```diff\\n-a\\n+b\\n```");
ttsLog.streams[0].resolve({ reason: "finished", heard: [] });
await tick();
finishAssistantStream();                                   // settle: the fallback runs, finds nothing
await tick();
finishAssistantStream();                                   // a later render must not re-arm it
await tick();
setBusy(false);
await tick();
console.log(JSON.stringify({
  plays: ttsLog.plays.length, state: voiceLoop.state,
  starts: mic.started, mode: voiceModeOn,
}));
"""
    )
    assert out["plays"] == 0
    assert out["state"] == "listening"
    assert out["starts"] == 2  # enable + the turn end
    assert out["mode"] is True


def test_rendering_history_with_voice_mode_on_does_not_speak_old_replies() -> None:
    """_refreshRetryButton runs on every history paint; with the mode on it
    must only speak the reply a voice turn is actually waiting on."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
// A replayed transcript: three finished replies, each with a speaker.
for (const text of ["one", "two", "three"]) {
  const el = new El("div"); el.className = "msg assistant";
  const body = new El("div"); body.className = "msg-body"; el.appendChild(body);
  const btn = new El("button"); btn.className = "msg-tts-btn"; el.appendChild(btn);
  messagesEl.appendChild(el);
}
_refreshRetryButton();                     // a history render / settle edge
_refreshRetryButton();
await tick();
console.log(JSON.stringify({ plays: ttsLog.plays.length, state: voiceLoop.state }));
"""
    )
    assert out == {"plays": 0, "state": "listening"}


def test_a_pending_reply_reference_is_not_replayed_by_a_history_render() -> None:
    """Once the fallback has spoken (or found nothing), the reference is gone:
    re-rendering history afterwards must not speak it again."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const el = new El("div"); el.className = "msg assistant";
const body = new El("div"); body.className = "msg-body";
body.appendChild(new Text_("the reply")); el.appendChild(body);
messagesEl.appendChild(el);
currentAssistantEl = el;                        // the bubble the reply streams into
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("the reply ");
ttsLog.streams[0].resolve({ reason: "finished", heard: [] });
await tick();
finishAssistantStream();
await tick();
const first = ttsLog.plays.length;
ttsLog.plays[0].resolve({ reason: "finished", heard: ["the reply"] });
await tick();
setBusy(false);
_refreshRetryButton();                     // a later history render
await tick();
console.log(JSON.stringify({ first, afterRender: ttsLog.plays.length, awaiting: voiceAwaitingReply }));
"""
    )
    assert out["first"] == 1
    assert out["afterRender"] == 1
    assert out["awaiting"] is None


# --- mic mute (the mic button inside voice mode) -----------------------------


def _voice_on() -> str:
    return """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
""" + _settle()


def test_the_mic_button_mutes_and_unmutes_without_leaving_voice_mode() -> None:
    out = _run(
        _voice_on()
        + """
const claimed = mic.opts.onToggle();
const muted = { on: voiceModeOn, muted: voiceLoop.muted, stopped: mic.stopped,
  discard: mic.lastDiscard, status: voiceStatusEl.attrs["data-state"],
  label: voiceStatusEl.textContent, cls: mic.button.classList.contains("is-muted"),
  pressed: mic.button.attrs["aria-pressed"] };
const started = mic.started;
mic.opts.onToggle();
console.log(JSON.stringify({ claimed, muted, reopened: mic.started - started,
  after: [voiceLoop.muted, voiceStatusEl.attrs["data-state"], mic.button.classList.contains("is-muted")] }));
"""
    )
    assert out["claimed"] is True
    assert out["muted"]["on"] is True and out["muted"]["muted"] is True
    assert out["muted"]["stopped"] == 1 and out["muted"]["discard"] is True
    assert out["muted"]["status"] == "muted" and "Mic off" in out["muted"]["label"]
    assert out["muted"]["cls"] is True and out["muted"]["pressed"] == "true"
    assert out["reopened"] == 1
    assert out["after"] == [False, "listening", False]


def test_a_muted_session_still_speaks_a_reply_and_keeps_the_mic_shut() -> None:
    out = _run(
        _voice_on()
        + """
mic.opts.onToggle();                    // mute
const before = mic.started;
setBusy(true);                          // a worker report arrives as a turn
_feedTtsStream("Job finished.");
const r = ttsLog.streams[0];
_endTtsStream();
r.resolve({ reason: "finished", heard: ["Job finished."] });
await tick();
setBusy(false);
await tick();
console.log(JSON.stringify({ streamed: ttsLog.streams.length, pushed: r.pushed.length,
  reopened: mic.started - before, state: voiceLoop.state, status: voiceStatusEl.attrs["data-state"] }));
"""
    )
    assert out["streamed"] == 1 and out["pushed"] >= 1
    assert out["reopened"] == 0
    assert out["state"] == "listening" and out["status"] == "muted"


def test_without_auto_stop_the_mic_button_keeps_ending_the_turn() -> None:
    """With auto-stop off the mic press is the only way to finish a spoken
    turn, so voice mode must not take it over."""
    out = _run(
        "autoStop = false;\n"
        + _voice_on()
        + """
console.log(JSON.stringify({ claimed: mic.opts.onToggle(), muted: voiceLoop.muted }));
"""
    )
    assert out["claimed"] is False
    assert out["muted"] is False


def test_outside_voice_mode_the_mic_button_dictates_as_before() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
console.log(JSON.stringify({ claimed: mic.opts.onToggle() }));
"""
    )
    assert out["claimed"] is False


def test_the_mute_switch_stays_usable_while_a_turn_runs() -> None:
    """The mic controller disables its button for a busy pane and for an
    upload unless the pane says the button is its switch (keepPressable)."""
    probe = """
setBusy(true);
const turn = mic.opts.keepPressable();
setBusy(false);
mic.opts.onState("recording");
mic.opts.onState("transcribing");
const clip = mic.opts.keepPressable();
voiceBtn.click();                       // voice mode off
console.log(JSON.stringify({ turn, clip, off: mic.opts.keepPressable() }));
"""
    assert _run(_voice_on() + probe) == {"turn": True, "clip": True, "off": False}
    # Without auto-stop the press ends the spoken turn: an ordinary mic button.
    assert _run("autoStop = false;\n" + _voice_on() + probe) == {
        "turn": False,
        "clip": False,
        "off": False,
    }


def test_the_pane_leaves_the_mic_buttons_disabled_state_to_the_mic() -> None:
    """One owner: the pane used to re-enable the button after syncBusy, which
    a later sync (every status change makes one) undid."""
    out = _run(
        _voice_on()
        + """
mic.button.disabled = true;
setBusy(true);
setBusy(false);
console.log(JSON.stringify({ disabled: mic.button.disabled }));
"""
    )
    assert out == {"disabled": True}


def test_muting_while_a_clip_is_transcribed_throws_the_clip_away() -> None:
    """The clip was delivered after an unmute and sent as a turn."""
    out = _run(
        _voice_on()
        + """
mic.opts.onState("recording");
mic.opts.onState("transcribing");
const before = { cancelled: mic.cancelled, started: mic.started };
mic.opts.onToggle();                    // mute: the clip is abandoned
const muted = { cancelled: mic.cancelled - before.cancelled, status: voiceStatusEl.attrs["data-state"] };
mic.opts.onState("idle");               // the abandoned upload settles
mic.opts.onToggle();                    // unmute
console.log(JSON.stringify({ muted, reopened: mic.started - before.started,
  state: voiceLoop.state, sent: sent.length }));
"""
    )
    assert out["muted"] == {"cancelled": 1, "status": "muted"}
    assert out["reopened"] == 1
    assert out["state"] == "listening"
    assert out["sent"] == 0


def test_turning_voice_mode_off_clears_the_mute_paint() -> None:
    out = _run(
        _voice_on()
        + """
mic.opts.onToggle();
voiceBtn.click();                       // voice mode off
console.log(JSON.stringify({ cls: mic.button.classList.contains("is-muted"),
  pressed: mic.button.attrs["aria-pressed"], on: voiceModeOn }));
"""
    )
    assert out["on"] is False
    assert out["cls"] is False and out["pressed"] == "false"


# ---------------------------------------------------------------------------
# Off unless just launched; the quiet-minute mic mute
# ---------------------------------------------------------------------------


def test_a_restored_voice_session_opens_with_voice_mode_off() -> None:
    # A reload, a browser restoring the tab, or a redeploy: the page did not
    # just launch this session, so it must not come back as a live mic.
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
console.log(JSON.stringify({ offered: voiceBtn.style.display, mode: voiceModeOn,
  started: mic.started, pressed: voiceBtn.attrs["aria-pressed"] }));
"""
    )
    assert out == {"offered": "", "mode": False, "started": 0, "pressed": "false"}


def test_a_launch_turns_voice_mode_on_once() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const first = { mode: voiceModeOn, started: mic.started, left: launched.size };
_voiceTurnOff();
voiceSetup = null; voiceLoop = null; voiceDoneProbe = null;
_applyVoiceRoles({ stt: true, tts: true });   // the same pane re-derives its offer
"""
        + _settle()
        + """
console.log(JSON.stringify({ first, again: voiceModeOn }));
"""
    )
    assert out["first"] == {"mode": True, "started": 1, "left": 0}
    assert out["again"] is False


# A later mount of the same session in the same page: a new pane instance, so
# its own state starts over.  Only the launcher's page-level record carries.
_REOPENED = """
voiceSetup = null; voiceLoop = null; voiceDoneProbe = null; voiceLaunch = null;
"""


def test_a_launch_is_not_left_behind_when_the_setting_is_off() -> None:
    """The launcher shows the Voice tab to a user who cannot read the switch,
    so a session can be launched while voice mode is off.  That mount takes the
    record.  Reopening the session after the switch is turned on must not come
    back as a live mic."""
    out = _run(
        """
voiceSetting = false;
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const first = { mode: voiceModeOn, left: launched.size };
voiceSetting = true;
"""
        + _REOPENED
        + """
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
console.log(JSON.stringify({ first, again: voiceModeOn, started: mic.started }));
"""
    )
    assert out == {"first": {"mode": False, "left": 0}, "again": False, "started": 0}


def test_a_launch_is_not_left_behind_when_a_speech_role_is_missing() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: false, tts: true });   // no dictation role: nothing to offer
"""
        + _settle()
        + """
const first = { mode: voiceModeOn, left: launched.size };
"""
        + _REOPENED
        + """
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
console.log(JSON.stringify({ first, again: voiceModeOn, started: mic.started }));
"""
    )
    assert out == {"first": {"mode": False, "left": 0}, "again": False, "started": 0}


def test_a_role_that_arrives_later_in_the_same_mount_still_opens_the_launch() -> None:
    """The record is kept for the mount that took it: a speech role resolving
    after the first look is the same deliberate launch."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: false, tts: true });
"""
        + _settle()
        + """
const first = voiceModeOn;
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
console.log(JSON.stringify({ first, then: voiceModeOn, started: mic.started }));
"""
    )
    assert out == {"first": False, "then": True, "started": 1}


def test_a_page_without_the_launcher_bridge_opens_off() -> None:
    out = _run(
        """
window.TS_APP = undefined;
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
console.log(JSON.stringify({ mode: voiceModeOn, started: mic.started }));
"""
    )
    assert out == {"mode": False, "started": 0}


def test_the_idle_mute_setting_reaches_the_loop_and_mutes_the_mic() -> None:
    out = _run(
        """
idleMuteSeconds = 45;
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const armed = loopTimers.filter((t) => !t.cleared).map((t) => t.ms);
loopTimers.filter((t) => !t.cleared)[0].fn();
console.log(JSON.stringify({ armed, muted: voiceLoop.muted, mode: voiceModeOn,
  stopped: mic.stopped, status: voiceStatusEl.textContent,
  micPressed: mic.button.attrs["aria-pressed"] }));
"""
    )
    assert out["armed"] == [45000]
    assert out["muted"] is True and out["mode"] is True
    assert out["stopped"] >= 1
    assert out["micPressed"] == "true"
    assert "press the mic" in out["status"].lower()


def test_speech_reaches_the_loop_and_restarts_the_idle_mute() -> None:
    out = _run(
        _voice_on()
        + """
const armed = loopTimers.filter((t) => !t.cleared);
const hook = typeof mic.opts.onSpeech;
if (hook === "function") mic.opts.onSpeech();
const after = loopTimers.filter((t) => !t.cleared);
console.log(JSON.stringify({ before: armed.length, hook,
  firstCleared: armed.length === 1 && armed[0].cleared,
  after: after.length, sameTime: after.length === 1 && after[0].ms === armed[0].ms,
  muted: voiceLoop.muted }));
"""
    )
    assert out == {
        "before": 1,
        "hook": "function",
        "firstCleared": True,
        "after": 1,
        "sameTime": True,
        "muted": False,
    }


def test_the_idle_mute_is_not_armed_without_auto_stop() -> None:
    """Without auto-stop there is no voice detector and no mute switch: the
    recording runs until the user presses the mic.  A countdown from mic-open
    would discard that clip mid-sentence and leave the mode muted, with a mic
    button that only starts plain dictation."""
    out = _run(
        "autoStop = false;\n"
        + _voice_on()
        + """
console.log(JSON.stringify({ armed: loopTimers.filter((t) => !t.cleared).length,
  mode: voiceModeOn, started: mic.started }));
"""
    )
    assert out == {"armed": 0, "mode": True, "started": 1}


def test_an_idle_mute_of_zero_never_arms() -> None:
    out = _run(
        """
idleMuteSeconds = 0;
personaRows = [{ ws_id: "coord-1", persona: "voice" }];
launched.add("coord-1");
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
console.log(JSON.stringify({ armed: loopTimers.length, mode: voiceModeOn }));
"""
    )
    assert out == {"armed": 0, "mode": True}


# What the mic controller leaves on its button after the browser refuses the
# microphone (stt_mic.js setDenied).
_BLOCKED = """
const blocked = "Microphone blocked";
mic.denied = true;
mic.button.disabled = true;
mic.button.title = blocked;
mic.button.setAttribute("aria-label", blocked);
"""


def test_a_blocked_microphone_stays_disabled_through_a_turn() -> None:
    """Voice mode re-enables the mic button on every busy edge so the mute
    switch stays pressable.  A blocked microphone is not a switch: its button
    stays disabled."""
    out = _run(
        _voice_on()
        + _BLOCKED
        + """
setBusy(true);
const during = mic.button.disabled;
setBusy(false);
console.log(JSON.stringify({ during, after: mic.button.disabled }));
"""
    )
    assert out == {"during": True, "after": True}


def test_a_blocked_microphone_keeps_its_guidance_when_the_mode_repaints() -> None:
    out = _run(
        _voice_on()
        + _BLOCKED
        + """
voiceBtn.click();                       // voice mode off repaints the mic button
console.log(JSON.stringify({ on: voiceModeOn, title: mic.button.title,
  label: mic.button.attrs["aria-label"], disabled: mic.button.disabled }));
"""
    )
    assert out == {
        "on": False,
        "title": "Microphone blocked",
        "label": "Microphone blocked",
        "disabled": True,
    }


def test_the_mute_paint_survives_the_mics_own_repaint() -> None:
    """Muting tells the recorder to stop; its stop event lands later, and the
    mic controller then repaints its button for dictation before it reports
    the new state.  The pane puts the switch's state back on that report, in
    both directions."""
    out = _run(
        _voice_on()
        + """
const paint = (pressed, label) => {     // what stt_mic.js syncButton writes
  mic.button.setAttribute("aria-pressed", pressed);
  mic.button.setAttribute("aria-label", label);
  mic.button.title = label;
};
const read = () => [mic.button.attrs["aria-pressed"], mic.button.attrs["aria-label"], mic.button.title];
mic.opts.onToggle();                    // mute
paint("false", "Record speech to text");
mic.opts.onState("idle");
const muted = read();
mic.opts.onToggle();                    // unmute: the recording starts a moment later
paint("true", "Stop recording and transcribe");
mic.opts.onState("recording");
console.log(JSON.stringify({ muted, listening: read(),
  cls: mic.button.classList.contains("is-muted") }));
"""
    )
    assert out["muted"][0] == "true"
    assert out["muted"][1].startswith("Microphone off") and out["muted"][2] == out["muted"][1]
    assert out["listening"][0] == "false"
    assert out["listening"][1].startswith("Turn the microphone off")
    assert out["listening"][2] == out["listening"][1]
    assert out["cls"] is False


def test_without_auto_stop_the_mic_keeps_its_own_labels_in_voice_mode() -> None:
    """With auto-stop off the press still ends the spoken turn, so the button
    is dictation's and the mic's own labels stand."""
    out = _run(
        "autoStop = false;\n"
        + _voice_on()
        + """
mic.button.setAttribute("aria-pressed", "true");
mic.button.setAttribute("aria-label", "Stop recording and transcribe");
mic.opts.onState("recording");
console.log(JSON.stringify({ pressed: mic.button.attrs["aria-pressed"],
  label: mic.button.attrs["aria-label"] }));
"""
    )
    assert out == {"pressed": "true", "label": "Stop recording and transcribe"}


def test_without_auto_stop_voice_mode_leaves_a_dictation_in_flight_on_its_button() -> None:
    """With auto-stop off the button stays dictation's.  Turning voice mode on
    or off repainted it as an idle mic all the same, so a dictation already
    recording lost its "stop" label and its pressed state until the clip
    ended."""
    out = _run(
        "autoStop = false;\n"
        + """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const label = "Stop recording and transcribe";   // stt_mic.js syncButton, recording
mic.button.setAttribute("aria-pressed", "true");
mic.button.setAttribute("aria-label", label);
mic.button.title = label;
const read = () => [mic.button.attrs["aria-pressed"], mic.button.attrs["aria-label"], mic.button.title];
voiceBtn.click();
const on = [voiceModeOn, read()];
voiceBtn.click();
console.log(JSON.stringify({ on, off: [voiceModeOn, read()] }));
"""
    )
    recording = ["true", "Stop recording and transcribe", "Stop recording and transcribe"]
    assert out == {"on": [True, recording], "off": [False, recording]}


def test_the_pane_owns_the_mic_buttons_label_only_while_it_is_the_mute_switch() -> None:
    """The mic's recording timer rewrites the tooltip with "activate to stop".
    While the button is voice mode's mic switch that is wrong (the press mutes
    and discards), so the pane tells the mic the label is its own.  In
    dictation, and in voice mode without auto-stop, the timer's text stands."""
    probe = (
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const before = mic.opts.ownsLabel();
voiceBtn.click();
const on = mic.opts.ownsLabel();
voiceBtn.click();
console.log(JSON.stringify({ before, on, off: mic.opts.ownsLabel() }));
"""
    )
    assert _run(probe) == {"before": False, "on": True, "off": False}
    assert _run("autoStop = false;\n" + probe) == {"before": False, "on": False, "off": False}


_VOICE_ON = _voice_on()

# One assistant bubble with a speaker, as a settled reply has.
_BUBBLE = """
function bubble() {
  const el = new El("div"); el.className = "msg assistant";
  const body = new El("div"); body.className = "msg-body"; el.appendChild(body);
  const btn = new El("button"); btn.className = "msg-tts-btn"; el.appendChild(btn);
  messagesEl.appendChild(el);
  return el;
}
"""


def test_a_second_segments_speech_keeps_the_mic_closed_after_the_turn_settles() -> None:
    """Text, a tool call, more text: two stream runs in one turn.  The first
    run ends while the turn is still running and must not reopen the mic under
    the second."""
    out = _run(
        _VOICE_ON
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");                 // thinking, busy=true
_feedTtsStream("first part. ");
_endTtsStream();                                // the segment's text is complete
ttsLog.streams[0].resolve({ reason: "finished", heard: ["first part."] });
await tick();
_feedTtsStream("second part. ");                // after the tool call
const before = mic.started;
setBusy(false);                                 // the turn settles mid-speech
const mid = { state: voiceLoop.state, started: mic.started - before };
ttsLog.streams[1].resolve({ reason: "finished", heard: ["second part."] });
await tick();
console.log(JSON.stringify({
  streams: ttsLog.streams.length, mid,
  after: voiceLoop.state, started: mic.started - before,
}));
"""
    )
    assert out["streams"] == 2
    assert out["mid"] == {"state": "speaking", "started": 0}
    assert out["after"] == "listening" and out["started"] == 1


def test_a_replaced_stream_runs_late_end_does_not_reopen_the_mic() -> None:
    """The second segment starts while the first is still speaking.  The
    player cancels the first run, whose end lands after the second began."""
    out = _run(
        _VOICE_ON
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("first part. ");
_endTtsStream();
_feedTtsStream("second part. ");                // replaces the run still speaking
ttsLog.streams[0].resolve({ reason: "cancelled", heard: [] });
await tick();
const before = mic.started;
setBusy(false);
const mid = { state: voiceLoop.state, started: mic.started - before };
ttsLog.streams[1].resolve({ reason: "finished", heard: ["second part."] });
await tick();
console.log(JSON.stringify({ mid, after: voiceLoop.state, started: mic.started - before }));
"""
    )
    assert out["mid"] == {"state": "speaking", "started": 0}
    assert out["after"] == "listening" and out["started"] == 1


def test_a_replaced_finished_reply_runs_end_does_not_reopen_the_mic() -> None:
    """audio.tts_stream is off, so each segment is spoken through the speaker
    path.  The second segment's play replaces the first, and the first play's
    `cancelled` must not end the turn under the second."""
    out = _run(
        _VOICE_ON
        + """
const one = bubble();
currentAssistantEl = one;
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("first part. ");
ttsLog.streams[0].resolve({ reason: "finished", heard: [] });   // the gate was off
await tick();
_endTtsStream();
finishAssistantStream();                        // the first segment plays
const two = bubble();
currentAssistantEl = two;
_feedTtsStream("second part. ");                // after the tool call
ttsLog.streams[1].resolve({ reason: "finished", heard: [] });
await tick();
_endTtsStream();
finishAssistantStream();                        // the second segment plays
ttsLog.plays[0].resolve({ reason: "cancelled", heard: [] });    // replaced by it
await tick();
const before = mic.started;
setBusy(false);
const mid = { state: voiceLoop.state, started: mic.started - before };
ttsLog.plays[1].resolve({ reason: "finished", heard: ["second part."] });
await tick();
console.log(JSON.stringify({
  plays: ttsLog.plays.length, mid,
  after: voiceLoop.state, started: mic.started - before,
}));
""",
        extra=_BUBBLE,
    )
    assert out["plays"] == 2
    assert out["mid"] == {"state": "speaking", "started": 0}
    assert out["after"] == "listening" and out["started"] == 1


# The player can still be speaking when a run reports its end: a queued reply,
# or an earlier segment behind one that had nothing to say.  idle() is the
# player's word for "nothing left to speak".
_IDLE_PLAYER = """
const idleWaiters = [];
ttsPlayer.idle = () => new Promise((r) => idleWaiters.push(r));
const goIdle = () => { for (const r of idleWaiters.splice(0)) r(); };
"""


def test_a_segment_with_nothing_to_say_does_not_end_the_turn_under_an_earlier_one() -> None:
    """The first segment is still speaking when the second, a code block,
    settles with nothing to say.  Its empty report waits for the player."""
    out = _run(
        _VOICE_ON
        + _IDLE_PLAYER
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("first part. ");
_endTtsStream();
const two = new El("div"); two.className = "msg assistant";     // code only: no speaker
messagesEl.appendChild(two);
currentAssistantEl = two;
_feedTtsStream("```diff```");
ttsLog.streams[1].resolve({ reason: "finished", heard: [] });
await tick();
_endTtsStream();
finishAssistantStream();                        // the fallback finds nothing to play
await tick();
const before = mic.started;
setBusy(false);
await tick();
const mid = { state: voiceLoop.state, started: mic.started - before };
ttsLog.streams[0].resolve({ reason: "finished", heard: ["first part."] });
await tick();
goIdle();                                       // the first segment's audio has ended
await tick();
console.log(JSON.stringify({ plays: ttsLog.plays.length, mid,
  after: voiceLoop.state, started: mic.started - before }));
"""
    )
    assert out["plays"] == 0
    assert out["mid"] == {"state": "speaking", "started": 0}
    assert out["after"] == "listening" and out["started"] == 1


def test_a_finished_reply_run_is_not_reported_until_the_player_is_idle() -> None:
    """The speaker path's run settles at its own last clip, like a stream
    run's.  The mic waits for the player here too."""
    out = _run(
        _VOICE_ON
        + _IDLE_PLAYER
        + """
const one = bubble();
currentAssistantEl = one;
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("the reply. ");
ttsLog.streams[0].resolve({ reason: "finished", heard: [] });   // the gate was off
await tick();
_endTtsStream();
finishAssistantStream();                        // the reply plays through the speaker path
setBusy(false);
const before = mic.started;
ttsLog.plays[0].resolve({ reason: "finished", heard: ["the reply."] });
await tick();
const mid = { state: voiceLoop.state, started: mic.started - before };
goIdle();
await tick();
console.log(JSON.stringify({ mid, after: voiceLoop.state, started: mic.started - before }));
""",
        extra=_BUBBLE,
    )
    assert out["mid"] == {"state": "speaking", "started": 0}
    assert out["after"] == "listening" and out["started"] == 1


def test_a_speaker_press_is_not_reported_until_the_player_is_idle() -> None:
    """A read-aloud the user started settles at its run's last clip as well."""
    out = _run(
        _VOICE_ON
        + _IDLE_PLAYER
        + """
const el = bubble();
const before = mic.started;
const run = _playReply(el, el.querySelector(".msg-tts-btn"));
run.resolve({ reason: "finished", heard: ["an earlier reply"] });
await tick();
const mid = { state: voiceLoop.state, started: mic.started - before };
goIdle();
await tick();
console.log(JSON.stringify({ mid, after: voiceLoop.state, started: mic.started - before }));
""",
        extra=_BUBBLE,
    )
    assert out["mid"] == {"state": "speaking", "started": 0}
    assert out["after"] == "listening" and out["started"] == 1


def test_voice_turned_on_over_the_last_clip_of_a_read_aloud_waits_for_idle() -> None:
    """The run settles at its last clip while that clip is still playing, so
    a read-aloud forgotten at `done` let the mode open the mic over its end."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + _IDLE_PLAYER
        + """
const el = bubble();
const run = _playReply(el, el.querySelector(".msg-tts-btn"));    // plain playback
run.resolve({ reason: "finished", heard: ["an earlier reply"] });
await tick();                                   // settled; the last clip still plays
voiceBtn.click();
const mid = { state: voiceLoop.state, started: mic.started };
goIdle();
await tick();
console.log(JSON.stringify({ mid, after: { state: voiceLoop.state, started: mic.started } }));
""",
        extra=_BUBBLE,
    )
    assert out["mid"] == {"state": "speaking", "started": 0}
    assert out["after"] == {"state": "listening", "started": 1}


def test_voice_mode_turned_on_mid_reply_waits_for_that_replys_speech() -> None:
    """Voice turned on while a reply is streaming: the rest of that reply is
    spoken.  The loop had not been told a turn was running, so it sat in
    listening, ignored the reply's speech and opened the mic at the idle edge,
    under the audio."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
busy = true;                                    // a reply is streaming
voiceBtn.click();                               // the user turns Voice on mid-turn
const opened = { state: voiceLoop.state, started: mic.started };
_feedTtsStream("the rest of the reply ");
const run = ttsLog.streams[0];
setBusy(false);                                 // the text is done; the audio is not
const idle = { state: voiceLoop.state, started: mic.started };
run.resolve({ reason: "finished", heard: ["the rest of the reply"] });
await tick();
console.log(JSON.stringify({ opened, idle, after: { state: voiceLoop.state, started: mic.started } }));
"""
    )
    assert out["opened"] == {"state": "thinking", "started": 0}
    assert out["idle"] == {"state": "speaking", "started": 0}
    assert out["after"] == {"state": "listening", "started": 1}


def test_turning_voice_mode_off_stops_what_is_playing() -> None:
    """The stream handle is dropped at stream_end while its run keeps speaking,
    so cancelling the handle alone left the reply playing in a pane whose voice
    mode was off."""
    out = _run(
        _VOICE_ON
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("The reply. ");
_endTtsStream();                                // stream_end: the run keeps draining
const before = ttsLog.stops;
_voiceTurnOff();
console.log(JSON.stringify({ before, stops: ttsLog.stops, mode: voiceModeOn }));
"""
    )
    assert out == {"before": 0, "stops": 1, "mode": False}


def test_turning_voice_mode_off_stops_the_finished_reply_fallback() -> None:
    """With audio.tts_stream off every voice reply is spoken through play(),
    whose run the pane never held, so turning the mode off could not stop it."""
    out = _run(
        _VOICE_ON
        + """
const el = bubble();
currentAssistantEl = el;
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("the reply ");
ttsLog.streams[0].resolve({ reason: "finished", heard: [] });   // the gate was off
await tick();
finishAssistantStream();                        // the settled reply is played instead
const played = ttsLog.plays.length;
_voiceTurnOff();
console.log(JSON.stringify({ played, stops: ttsLog.stops }));
""",
        extra=_BUBBLE,
    )
    assert out == {"played": 1, "stops": 1}


def test_a_reply_still_waiting_for_its_speaker_is_not_spoken_after_voice_mode_goes_off() -> None:
    """The reply whose stream run made no audio waits for its bubble to settle.
    Turning the mode off in between has to forget it, or the settle edge reads
    the reply aloud into a pane that is no longer in voice mode."""
    out = _run(
        _VOICE_ON
        + """
const el = bubble();
currentAssistantEl = el;
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("the reply ");
ttsLog.streams[0].resolve({ reason: "finished", heard: [] });
await tick();                                   // waiting: the bubble is still streaming
_voiceTurnOff();
finishAssistantStream();                        // the reply settles with the mode off
console.log(JSON.stringify({ plays: ttsLog.plays.length }));
""",
        extra=_BUBBLE,
    )
    assert out == {"plays": 0}


# ---------------------------------------------------------------------------
# A speaker press while the mode is on
# ---------------------------------------------------------------------------


def test_a_speaker_press_while_listening_closes_the_mic_until_the_playback_ends() -> None:
    """Pressing the speaker on an earlier reply played it with the mic open:
    the detector heard the read-aloud and it was sent as a new turn."""
    out = _run(
        _VOICE_ON
        + """
const el = bubble();
const before = { state: voiceLoop.state, started: mic.started, stopped: mic.stopped };
const run = _playReply(el, el.querySelector(".msg-tts-btn"));
const during = {
  state: voiceLoop.state, stopped: mic.stopped - before.stopped,
  sameRun: run === ttsLog.plays[0], played: ttsLog.plays[0].el === el,
};
run.resolve({ reason: "finished", heard: ["an earlier reply"] });
await tick();
console.log(JSON.stringify({
  before, during, after: voiceLoop.state, started: mic.started - before.started,
}));
""",
        extra=_BUBBLE,
    )
    assert out["before"]["state"] == "listening"
    assert out["during"] == {"state": "speaking", "stopped": 1, "sameRun": True, "played": True}
    assert out["after"] == "listening" and out["started"] == 1


def test_a_speaker_press_during_a_spoken_reply_does_not_reopen_the_mic_under_it() -> None:
    """The press replaces the reply being read, which then reports
    `cancelled`.  That end is not the end of what is playing now."""
    out = _run(
        _VOICE_ON
        + """
const el = bubble();
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("the reply. ");
_endTtsStream();
setBusy(false);                                 // the turn settled; the reply is still read
const before = mic.started;
const manual = _playReply(el, el.querySelector(".msg-tts-btn"));    // replaces it
ttsLog.streams[0].resolve({ reason: "cancelled", heard: ["the"] });
await tick();
const mid = { state: voiceLoop.state, started: mic.started - before };
manual.resolve({ reason: "finished", heard: ["an earlier reply"] });
await tick();
console.log(JSON.stringify({ mid, after: voiceLoop.state, started: mic.started - before }));
""",
        extra=_BUBBLE,
    )
    assert out["mid"] == {"state": "speaking", "started": 0}
    assert out["after"] == "listening" and out["started"] == 1


def test_a_speaker_press_that_only_stops_playback_starts_nothing() -> None:
    """Pressing the playing button again stops it and starts no run; the
    stopped run reports its own end."""
    out = _run(
        _VOICE_ON
        + """
const el = bubble();
ttsPlayer.play = () => undefined;
const run = _playReply(el, el.querySelector(".msg-tts-btn"));
console.log(JSON.stringify({
  run: run === undefined, mode: voiceModeOn, state: voiceLoop.state, stopped: mic.stopped,
}));
""",
        extra=_BUBBLE,
    )
    assert out == {"run": True, "mode": True, "state": "listening", "stopped": 0}


def test_a_speaker_press_outside_voice_mode_is_plain_playback() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const el = bubble();
const run = _playReply(el, el.querySelector(".msg-tts-btn"));
run.resolve({ reason: "finished", heard: ["x"] });
await tick();
console.log(JSON.stringify({
  played: ttsLog.plays.length, sameRun: run === ttsLog.plays[0], mode: voiceModeOn,
  loop: voiceLoop === null, started: mic.started, stopped: mic.stopped,
}));
""",
        extra=_BUBBLE,
    )
    assert out == {
        "played": 1,
        "sameRun": True,
        "mode": False,
        "loop": True,
        "started": 0,
        "stopped": 0,
    }


def test_a_speaker_press_whose_run_cannot_report_its_end_stands_voice_mode_down() -> None:
    out = _run(
        _VOICE_ON
        + """
const el = bubble();
ttsPlayer.play = () => ({});                    // an older player: a run with no `done`
_playReply(el, el.querySelector(".msg-tts-btn"));
console.log(JSON.stringify({
  mode: voiceModeOn, state: voiceLoop.state, shown: voiceBtn.style.display,
}));
""",
        extra=_BUBBLE,
    )
    assert out == {"mode": False, "state": "off", "shown": "none"}


def test_every_speaker_button_plays_through_the_voice_aware_path() -> None:
    add = _body("  function _addTtsActions() {")
    assert "_playReply" in add
    assert "ttsPlayer.play(" not in add


# ---------------------------------------------------------------------------
# One Voice mode per page
# ---------------------------------------------------------------------------

# Counts how often the pane gives its claim back.
_COUNT_RELEASES = """
let released = 0;
const realClaim = claimVoiceMode;
claimVoiceMode = (fn) => { const give = realClaim(fn); return () => { released++; give(); }; };
"""


def test_turning_voice_mode_on_takes_it_from_the_pane_that_had_it() -> None:
    """A pane keeps running when another is in front.  Two in voice mode both
    recorded the same sentence and both sent it."""
    out = _run(
        """
let other = 0;
claimVoiceMode(() => { other++; });             // another pane is in voice mode
"""
        + _VOICE_ON
        + """
const on = { other, mode: voiceModeOn, state: voiceLoop.state };
claimVoiceMode(() => {});                       // and now another pane takes it
console.log(JSON.stringify({
  on, mode: voiceModeOn, state: voiceLoop.state, stopped: mic.stopped,
  pressed: voiceBtn.attrs["aria-pressed"], status: voiceStatusEl.textContent,
  hidden: voiceStatusEl.hidden, playerStops: ttsLog.stops,
}));
"""
    )
    assert out["on"] == {"other": 1, "mode": True, "state": "listening"}
    assert out["mode"] is False and out["state"] == "off"
    assert out["stopped"] >= 1 and out["playerStops"] >= 1
    assert out["pressed"] == "false"
    # The pane says why its mode went off, for whoever comes back to it.
    assert out["status"] == "Voice mode is now on in another session"
    assert out["hidden"] is False


def test_turning_voice_mode_off_gives_the_page_back() -> None:
    out = _run(
        _COUNT_RELEASES
        + _VOICE_ON
        + """
_voiceTurnOff();
const afterOff = released;
claimVoiceMode(() => {});                       // another pane turns it on later
console.log(JSON.stringify({
  afterOff, status: voiceStatusEl.textContent, hidden: voiceStatusEl.hidden,
}));
"""
    )
    assert out["afterOff"] == 1
    # Nothing reaches into a pane whose mode was already off.
    assert out["status"] == "" and out["hidden"] is True


def test_a_destroyed_pane_gives_the_page_back() -> None:
    out = _run(
        _COUNT_RELEASES
        + _VOICE_ON
        + """
destroy();
console.log(JSON.stringify({ released }));
"""
    )
    assert out == {"released": 1}


def test_the_status_of_a_mode_taken_over_is_cleared_when_it_comes_back_on() -> None:
    out = _run(
        _VOICE_ON
        + """
claimVoiceMode(() => {});
const moved = voiceStatusEl.textContent;
_voiceTurnOn();
console.log(JSON.stringify({ moved, status: voiceStatusEl.textContent, mode: voiceModeOn }));
"""
    )
    assert out["moved"] == "Voice mode is now on in another session"
    assert out["status"].startswith("Listening") and out["mode"] is True


# ---------------------------------------------------------------------------
# A clip that is still uploading when the mic window closes
# ---------------------------------------------------------------------------


def test_closing_the_mic_window_abandons_the_clip_that_is_uploading() -> None:
    """mic.stop(true) discards only a clip that is still recording.  One
    already uploading was delivered later: sent after Voice went off and on,
    or left in the composer for the next spoken turn to carry."""
    out = _run(
        _VOICE_ON
        + """
mic.opts.onState("recording");
mic.opts.onState("transcribing");               // the clip is on its way
setBusy(true);                                  // a typed turn starts
const typed = { cancelled: mic.cancelled, discard: mic.lastDiscard };
setBusy(false);
mic.opts.onState("recording");
mic.opts.onState("transcribing");
_voiceTurnOff();                                // the user walks away
console.log(JSON.stringify({ typed, off: mic.cancelled }));
"""
    )
    assert out["typed"] == {"cancelled": 1, "discard": True}
    assert out["off"] == 2


def test_a_mic_module_without_cancel_upload_still_closes_the_mic() -> None:
    out = _run(
        _VOICE_ON
        + """
delete mic.cancelUpload;                        // a shared module that predates it
setBusy(true);
console.log(JSON.stringify({ state: voiceLoop.state, stopped: mic.stopped }));
"""
    )
    assert out == {"state": "thinking", "stopped": 1}


# ---------------------------------------------------------------------------
# The mic button while the loop keeps the mic shut
# ---------------------------------------------------------------------------


def test_the_mic_button_is_closed_while_a_reply_is_read() -> None:
    """A turn usually goes idle long before its read-aloud ends, and the mic
    button followed only the turn: live during Speaking, so a press recorded
    the reply."""
    out = _run(
        _VOICE_ON
        + """
const listening = mic.opts.isBusy();
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("the reply. ");
_endTtsStream();
setBusy(false);                                 // the turn settled; the reply is still read
const speaking = {
  state: voiceLoop.state, busy, closed: mic.opts.isBusy(),
  lastSync: mic.synced[mic.synced.length - 1],
};
const syncs = mic.synced.length;
ttsLog.streams[0].resolve({ reason: "finished", heard: ["the reply."] });
await tick();
const after = {
  state: voiceLoop.state, closed: mic.opts.isBusy(),
  resynced: mic.synced.length > syncs, lastSync: mic.synced[mic.synced.length - 1],
};
_voiceTurnOff();
console.log(JSON.stringify({ listening, speaking, after, off: mic.opts.isBusy() }));
"""
    )
    assert out["listening"] is False
    assert out["speaking"] == {"state": "speaking", "busy": False, "closed": True, "lastSync": True}
    # The button comes back with the mic, not at the next turn edge.
    assert out["after"] == {
        "state": "listening",
        "closed": False,
        "resynced": True,
        "lastSync": False,
    }
    assert out["off"] is False


def test_the_mic_button_is_closed_during_a_read_aloud_the_user_started() -> None:
    out = _run(
        _VOICE_ON
        + """
const el = bubble();
const run = _playReply(el, el.querySelector(".msg-tts-btn"));
const during = { closed: mic.opts.isBusy(), lastSync: mic.synced[mic.synced.length - 1] };
run.resolve({ reason: "finished", heard: ["x"] });
await tick();
console.log(JSON.stringify({ during, after: mic.opts.isBusy() }));
""",
        extra=_BUBBLE,
    )
    assert out["during"] == {"closed": True, "lastSync": True}
    assert out["after"] is False


def test_outside_voice_mode_the_mic_button_follows_the_turn_alone() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const idle = mic.opts.isBusy();
setBusy(true);
const turn = mic.opts.isBusy();
setBusy(false);
console.log(JSON.stringify({ idle, turn, after: mic.opts.isBusy() }));
"""
    )
    assert out == {"idle": False, "turn": True, "after": False}


# ---------------------------------------------------------------------------
# Voice mode turned on over something already under way
# ---------------------------------------------------------------------------


def test_voice_turned_on_mid_turn_leaves_a_dictation_still_uploading_alone() -> None:
    """The loop never opened the mic (a turn is running), so it has nothing to
    discard: a sentence dictated just before must still reach the composer."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
busy = true;                                    // a reply is streaming
voiceBtn.click();                               // the user turns Voice on mid-turn
console.log(JSON.stringify({
  state: voiceLoop.state, started: mic.started, stopped: mic.stopped, cancelled: mic.cancelled,
}));
"""
    )
    assert out == {"state": "thinking", "started": 0, "stopped": 0, "cancelled": 0}


def test_a_dictation_from_before_the_mode_outlives_every_way_out_of_it() -> None:
    """A sentence dictated with the mic button was still uploading when Voice
    came on.  Closing the mic again abandoned whatever upload was newest, which
    was that one: the sentence was lost without a message.  Only a clip that was
    recorded in the mode is the loop's to drop."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const el = bubble();
const read = () => _playReply(el, el.querySelector(".msg-tts-btn"));
const clip = () => { mic.opts.onState("recording"); mic.opts.onState("transcribing"); };
const ways = {
  off: () => voiceBtn.click(),
  typed: () => setBusy(true),
  speaker: read,
  moved: () => claimVoiceMode(() => {}),
  other: () => otherPlays(),
  muted: () => mic.opts.onToggle(),
};
const dropped = { dictated: {}, spoken: {} };
const measure = (whose, name, leave) => {
  const n = mic.cancelled;
  leave();
  dropped[whose][name] = mic.cancelled - n;
  if (voiceModeOn) voiceBtn.click();
  setBusy(false);
  pageRuns.playing = ttsManualRun = null;
};
for (const [name, leave] of Object.entries(ways)) {
  clip();                                       // dictated, then Voice comes on
  voiceBtn.click();
  measure("dictated", name, leave);
  voiceBtn.click();
  clip();                                       // spoken in the mode
  measure("spoken", name, leave);
}
clip();
read();                                         // Voice comes on under a read-aloud ...
voiceBtn.click();
measure("dictated", "waiting", ways.off);       // ... and goes off before its mic opened
console.log(JSON.stringify(dropped));
""",
        extra=_BUBBLE,
    )
    ways = ("off", "typed", "speaker", "moved", "other", "muted")
    assert out["dictated"] == dict.fromkeys((*ways, "waiting"), 0)
    assert out["spoken"] == dict.fromkeys(ways, 1)


def test_voice_turned_on_under_a_read_aloud_waits_for_it_to_end() -> None:
    """A speaker pressed before the mode came on is still playing: the mic
    opened under it, heard the read-aloud and sent it as a turn."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const el = bubble();
const run = _playReply(el, el.querySelector(".msg-tts-btn"));    // plain playback
voiceBtn.click();                               // Voice comes on under it
const during = {
  state: voiceLoop.state, started: mic.started, stopped: mic.stopped, cancelled: mic.cancelled,
};
run.resolve({ reason: "finished", heard: ["an earlier reply"] });
await tick();
console.log(JSON.stringify({ during, after: { state: voiceLoop.state, started: mic.started } }));
""",
        extra=_BUBBLE,
    )
    assert out["during"] == {"state": "speaking", "started": 0, "stopped": 0, "cancelled": 0}
    assert out["after"] == {"state": "listening", "started": 1}


def test_a_read_aloud_that_has_ended_does_not_hold_the_mic_shut() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const el = bubble();
const run = _playReply(el, el.querySelector(".msg-tts-btn"));
run.resolve({ reason: "finished", heard: ["an earlier reply"] });
await tick();
voiceBtn.click();
console.log(JSON.stringify({ state: voiceLoop.state, started: mic.started }));
""",
        extra=_BUBBLE,
    )
    assert out == {"state": "listening", "started": 1}


def test_a_read_aloud_replaced_before_voice_came_on_is_not_the_one_waited_for() -> None:
    """Two presses with the mode off: the second replaced the first, whose
    late end must not be taken for the end of the one still playing."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const a = bubble(), b = bubble();
const first = _playReply(a, a.querySelector(".msg-tts-btn"));
const second = _playReply(b, b.querySelector(".msg-tts-btn"));
first.resolve({ reason: "cancelled", heard: [] });   // the replaced run ends late
await tick();
voiceBtn.click();
const mid = { state: voiceLoop.state, started: mic.started };
second.resolve({ reason: "finished", heard: ["b"] });
await tick();
console.log(JSON.stringify({ mid, after: { state: voiceLoop.state, started: mic.started } }));
""",
        extra=_BUBBLE,
    )
    assert out["mid"] == {"state": "speaking", "started": 0}
    assert out["after"] == {"state": "listening", "started": 1}


def test_a_plain_press_whose_run_cannot_report_its_end_leaves_the_offer_alone() -> None:
    """Outside the mode nothing waits on the run, so there is nothing to stand
    down: the Voice button stays where it was."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const el = bubble();
ttsPlayer.play = () => ({});                    // an older player: a run with no `done`
_playReply(el, el.querySelector(".msg-tts-btn"));
voiceBtn.click();                               // and the mode still comes on
console.log(JSON.stringify({
  shown: voiceBtn.style.display, mode: voiceModeOn, state: voiceLoop.state, started: mic.started,
}));
""",
        extra=_BUBBLE,
    )
    assert out == {"shown": "", "mode": True, "state": "listening", "started": 1}


# ---------------------------------------------------------------------------
# A recording the silence detector cannot watch
# ---------------------------------------------------------------------------

_NO_DETECTOR = """
mic.opts.onState("recording");
const before = mic.stopped;
mic.opts.onAutoStop(ARMED);
console.log(JSON.stringify({ on: voiceModeOn, loop: voiceLoop ? voiceLoop.state : null,
  stopped: mic.stopped - before, status: voiceStatusEl.attrs["data-state"],
  label: voiceStatusEl.textContent, hidden: voiceStatusEl.hidden,
  pressed: voiceBtn.attrs["aria-pressed"], offered: voiceBtn.style.display }));
"""


def test_a_recording_the_detector_cannot_watch_stands_voice_mode_down() -> None:
    """With auto-stop on the mic button is the mute switch, so with no
    detector nothing ends a clip: the mode recorded for ever."""
    out = _run(_voice_on() + _NO_DETECTOR.replace("ARMED", "false"))
    assert out["on"] is False and out["loop"] == "off"
    # The clip nobody could end is discarded with the mode.
    assert out["stopped"] >= 1
    assert out["status"] == "no-detector"
    assert "cannot tell when you stop talking" in out["label"]
    assert out["hidden"] is False
    assert out["pressed"] == "false"
    # Still offered: the next page load may have a detector.
    assert out["offered"] == ""


def test_an_armed_detector_changes_nothing() -> None:
    out = _run(_voice_on() + _NO_DETECTOR.replace("ARMED", "true"))
    assert out["on"] is True and out["loop"] == "listening"
    assert out["stopped"] == 0 and out["status"] == "listening"


def test_without_auto_stop_voice_mode_does_not_need_the_detector() -> None:
    """The mic press ends the turn there, so an unarmed detector is the
    ordinary case, not a fault."""
    out = _run("autoStop = false;\n" + _voice_on() + _NO_DETECTOR.replace("ARMED", "false"))
    assert out["on"] is True and out["loop"] == "listening"
    assert out["stopped"] == 0 and out["status"] == "listening"


def test_plain_dictation_without_a_detector_says_nothing_about_voice_mode() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + _NO_DETECTOR.replace("ARMED", "false")
    )
    assert out["on"] is False
    assert out["stopped"] == 0
    assert out["label"] == "" and out["hidden"] is True


def test_turning_voice_mode_back_on_clears_the_detector_message() -> None:
    out = _run(
        _voice_on()
        + """
mic.opts.onState("recording");
mic.opts.onAutoStop(false);
voiceBtn.click();
console.log(JSON.stringify({ on: voiceModeOn, status: voiceStatusEl.attrs["data-state"] }));
"""
    )
    assert out == {"on": True, "status": "listening"}


# ---------------------------------------------------------------------------
# Audio another session on the page starts
# ---------------------------------------------------------------------------


_HELD = """
const held = () => ({
  state: voiceLoop.state, held: voiceLoop.held, closed: _voiceMicClosed(),
  status: voiceStatusEl.textContent,
});
"""
_WAITING = "Waiting for another session\u2019s audio\u2026"


def test_another_sessions_audio_closes_the_mic_until_it_ends() -> None:
    """Each pane has its own player.  A speaker pressed in another session
    played into this pane's open mic, and the read-aloud was sent as a turn."""
    out = _run(
        _VOICE_ON
        + _HELD
        + """
const before = { state: voiceLoop.state, started: mic.started, stopped: mic.stopped };
const run = otherPlays();
const during = { ...held(), stopped: mic.stopped - before.stopped, started: mic.started - before.started };
run.resolve({ reason: "finished", heard: ["the other session's reply"] });
await tick();
console.log(JSON.stringify({
  before: before.state, during, after: held(), started: mic.started - before.started,
}));
"""
    )
    assert out["before"] == "listening"
    # The mic button is closed with it: a press would record the read-aloud.
    assert out["during"] == {
        "state": "listening",
        "held": True,
        "closed": True,
        "status": _WAITING,
        "stopped": 1,
        "started": 0,
    }
    assert out["after"] == {
        "state": "listening",
        "held": False,
        "closed": False,
        "status": "Listening\u2026",
    }
    assert out["started"] == 1


def test_a_failure_while_closing_the_mic_still_ends_the_hold() -> None:
    """The end of the other audio is the only edge that reopens the mic.  It
    was hooked up after the mic was closed, so a failure in between left the
    pane waiting until the mode was turned off."""
    out = _run(
        _VOICE_ON
        + _HELD
        + """
const before = mic.started;
const stop = mic.stop;
mic.stop = function () { mic.stop = stop; throw new Error("the mic would not stop"); };
let threw = false;
try { otherPlays(); } catch (_e) { threw = true; }
const during = voiceLoop.held;
pageRuns.playing.run.resolve({ reason: "finished", heard: ["the other session's reply"] });
await tick();
console.log(JSON.stringify({ threw, during, after: held(), started: mic.started - before }));
"""
    )
    assert out["threw"] is True and out["during"] is True
    assert out["after"] == {
        "state": "listening",
        "held": False,
        "closed": False,
        "status": "Listening\u2026",
    }
    assert out["started"] == 1


def test_another_sessions_audio_over_a_spoken_reply_keeps_the_mic_closed() -> None:
    """Starting a run stops every other player on the page, so this pane's
    reply reports `cancelled` and the turn is over.  The mic opened there,
    under the other session's audio."""
    out = _run(
        _VOICE_ON
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
_feedTtsStream("the reply. ");
_endTtsStream();
setBusy(false);                                 // the turn settled; the reply is still read
const before = mic.started;
const other = otherPlays();                     // the page stops this pane's player
ttsLog.streams[0].resolve({ reason: "cancelled", heard: ["the"] });
await tick();
const mid = { state: voiceLoop.state, held: voiceLoop.held, started: mic.started - before };
other.resolve({ reason: "cancelled", heard: [] });   // stopped by hand: the mic is due back
await tick();
console.log(JSON.stringify({ mid, after: voiceLoop.state, started: mic.started - before }));
"""
    )
    assert out["mid"] == {"state": "listening", "held": True, "started": 0}
    assert out["after"] == "listening" and out["started"] == 1


def test_a_reply_that_starts_over_another_sessions_audio_is_still_waited_for() -> None:
    """The reply's run exists before its first clip.  A speaker pressed in
    another session in that window is stopped by the reply when it starts to
    speak; that end must not pass for the end of the reply."""
    out = _run(
        _VOICE_ON
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
const before = mic.started;
_feedTtsStream("the reply. ");                  // the run exists; nothing spoken yet
const other = otherPlays();
other.resolve({ reason: "cancelled", heard: [] });   // the reply's first clip took the page
await tick();
_endTtsStream();
setBusy(false);                                 // the turn settles; the reply is still read
const mid = { state: voiceLoop.state, started: mic.started - before };
ttsLog.streams[0].resolve({ reason: "finished", heard: ["the reply."] });
await tick();
console.log(JSON.stringify({ mid, after: voiceLoop.state, started: mic.started - before }));
"""
    )
    assert out["mid"] == {"state": "speaking", "started": 0}
    assert out["after"] == "listening" and out["started"] == 1


def test_a_turn_stopped_under_another_sessions_audio_gets_its_mic_back() -> None:
    """The turn ended while the other session's read-aloud played on.  The
    mic was refused for that audio, and nothing opened it when the audio
    ended: the status read Listening with the mic shut."""
    out = _run(
        _VOICE_ON
        + """
composer.value = "hello";
mic.opts.onTranscript("hello");
const before = mic.started;
const other = otherPlays();
_feedTtsStream("the reply. ");
ttsLog.streams[0].resolve({ reason: "cancelled", heard: [] });   // Stop, in this pane
await tick();
setBusy(false);
const mid = { state: voiceLoop.state, held: voiceLoop.held, started: mic.started - before };
other.resolve({ reason: "finished", heard: ["the other session's reply"] });
await tick();
console.log(JSON.stringify({
  mid, after: voiceLoop.state, started: mic.started - before, status: voiceStatusEl.textContent,
}));
"""
    )
    assert out["mid"] == {"state": "listening", "held": True, "started": 0}
    assert out["after"] == "listening" and out["started"] == 1
    assert out["status"] == "Listening\u2026"


def test_a_run_replaced_in_another_session_does_not_reopen_the_mic_when_it_ends() -> None:
    """A second press over there replaces the first run, which reports
    `cancelled` a moment later.  That is not the end of what is playing."""
    out = _run(
        _VOICE_ON
        + """
const before = mic.started;
const first = otherPlays(), second = otherPlays();
first.resolve({ reason: "cancelled", heard: [] });
await tick();
const mid = { held: voiceLoop.held, started: mic.started - before };
second.resolve({ reason: "finished", heard: ["the second read-aloud"] });
await tick();
console.log(JSON.stringify({ mid, held: voiceLoop.held, started: mic.started - before }));
"""
    )
    assert out["mid"] == {"held": True, "started": 0}
    assert out["held"] is False and out["started"] == 1


def test_voice_turned_on_under_another_sessions_audio_waits_for_it() -> None:
    """The run was announced before this pane was watching."""
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const other = otherPlays();
voiceBtn.click();
const mid = { held: voiceLoop.held, started: mic.started, stopped: mic.stopped };
other.resolve({ reason: "finished", heard: ["the other session's reply"] });
await tick();
console.log(JSON.stringify({ mid, after: { held: voiceLoop.held, started: mic.started } }));
"""
    )
    # Never opened under the audio, so there was nothing to close either.
    assert out["mid"] == {"held": True, "started": 0, "stopped": 0}
    assert out["after"] == {"held": False, "started": 1}


def test_another_sessions_audio_that_ended_does_not_hold_the_mic_shut() -> None:
    out = _run(
        """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
"""
        + _settle()
        + """
const other = otherPlays();
other.resolve({ reason: "finished", heard: ["over before the mode came on"] });
await tick();
voiceBtn.click();
console.log(JSON.stringify({ held: voiceLoop.held, started: mic.started }));
"""
    )
    assert out == {"held": False, "started": 1}


def test_a_run_of_this_panes_own_player_is_left_to_the_pane() -> None:
    """The pane reports its own runs itself (a reply's speech, a speaker
    press), and the page names this pane's run too while it plays.  Held on
    its own run, the pane would wait on audio nobody else will report."""
    out = _run(
        _VOICE_ON
        + """
const before = { started: mic.started, stopped: mic.stopped };
otherPlays(ttsPlayer);                          // announced by the page like any other
const told = { held: voiceLoop.held, stopped: mic.stopped - before.stopped };
_voiceTurnOff();
voiceBtn.click();                               // on again while the page still names that run
console.log(JSON.stringify({ told, held: voiceLoop.held, started: mic.started - before.started }));
"""
    )
    assert out["told"] == {"held": False, "stopped": 0}
    assert out["held"] is False and out["started"] == 1


def test_only_the_pane_in_voice_mode_watches_the_page() -> None:
    out = _run(
        """
const watching = () => [pageRuns.watchers.size, pageMics.watchers.size];
const off = watching();
"""
        + _VOICE_ON
        + """
const on = watching();
_voiceTurnOff();
const offAgain = watching();
voiceBtn.click();
claimVoiceMode(() => {});                       // another pane takes the mode
const taken = watching();
voiceBtn.click();
destroy();
console.log(JSON.stringify({ off, on, offAgain, taken, destroyed: watching() }));
"""
    )
    assert out == {
        "off": [0, 0],
        "on": [1, 1],
        "offAgain": [0, 0],
        "taken": [0, 0],
        "destroyed": [0, 0],
    }


def test_a_late_end_from_the_other_session_does_not_reach_a_pane_out_of_the_mode() -> None:
    out = _run(
        _VOICE_ON
        + """
const other = otherPlays();
_voiceTurnOff();
other.resolve({ reason: "finished", heard: [] });
await tick();
console.log(JSON.stringify({ state: voiceLoop.state, mode: voiceModeOn, started: mic.started }));
"""
    )
    assert out == {"state": "off", "mode": False, "started": 1}


_WAITING_MIC = "Waiting for another session\u2019s microphone\u2026"

# A pane whose Voice button is offered but off.
_VOICE_OFFERED = """
personaRows = [{ ws_id: "coord-1", persona: "coordinator" }];
_applyVoiceRoles({ stt: true, tts: true });
""" + _settle()


def test_dictating_in_another_session_closes_this_panes_mic_until_it_ends() -> None:
    """A pane keeps running behind the one in front.  A sentence dictated in
    another session was recorded here as well, and sent as a turn."""
    out = _run(
        _VOICE_ON
        + _HELD
        + """
const before = { started: mic.started, stopped: mic.stopped };
pageMic(OTHER_MIC, true);
const during = { ...held(), stopped: mic.stopped - before.stopped, started: mic.started - before.started };
pageMic(OTHER_MIC, false);
console.log(JSON.stringify({ during, after: held(), started: mic.started - before.started }));
"""
    )
    # The mic button is closed with it, as for another session's audio.
    assert out["during"] == {
        "state": "listening",
        "held": True,
        "closed": True,
        "status": _WAITING_MIC,
        "stopped": 1,
        "started": 0,
    }
    assert out["after"] == {
        "state": "listening",
        "held": False,
        "closed": False,
        "status": "Listening\u2026",
    }
    assert out["started"] == 1


def test_a_sentence_just_spoken_is_sent_when_a_dictation_starts_elsewhere() -> None:
    """The recorder takes a moment to close.  Until the mic reports the clip the pane
    leaves it alone: with the mic held shut, bringing its button in line gives up
    whatever it is recording."""
    out = _run(
        _VOICE_ON
        + """
mic.heard = true;
const before = [mic.stopped, mic.synced.length];
pageMic(OTHER_MIC, true);
const closing = [mic.finished, mic.stopped - before[0], mic.synced.length - before[1]];
mic.opts.onState("transcribing");
const { cancelled } = mic, status = voiceStatusEl.textContent;
composer.value = "what is new"; mic.opts.onTranscript("what is new");
console.log(JSON.stringify({ closing, status, cancelled, sent }));
"""
    )
    assert out == {
        "closing": [1, 0, 0],
        "status": "Transcribing\u2026",
        "cancelled": 0,
        "sent": ["what is new"],
    }


def test_a_sentence_already_being_transcribed_outlives_a_dictation_elsewhere() -> None:
    """Its recording had ended before the other microphone opened, so it is a
    finished sentence spoken to this session."""
    out = _run(
        _VOICE_ON
        + """
mic.opts.onState("recording");
mic.opts.onState("transcribing");
pageMic(OTHER_MIC, true);
const cancelled = mic.cancelled;
composer.value = "what is new";
mic.opts.onTranscript("what is new");
console.log(JSON.stringify({ cancelled, sent, state: voiceLoop.state }));
"""
    )
    assert out == {"cancelled": 0, "sent": ["what is new"], "state": "thinking"}


def test_voice_turned_on_while_another_session_is_dictated_into_waits_for_it() -> None:
    """That microphone was open before this pane was watching."""
    out = _run(
        _VOICE_OFFERED
        + """
pageMic(OTHER_MIC, true);
voiceBtn.click();
const mid = { held: voiceLoop.held, started: mic.started, stopped: mic.stopped };
pageMic(OTHER_MIC, false);
console.log(JSON.stringify({ mid, after: { held: voiceLoop.held, started: mic.started } }));
"""
    )
    # Never opened beside the other one, so there was nothing to close either.
    assert out["mid"] == {"held": True, "started": 0, "stopped": 0}
    assert out["after"] == {"held": False, "started": 1}


def test_the_panes_own_microphone_does_not_hold_it_shut() -> None:
    """The page's record has this pane's mic on it too, from its first clip."""
    out = _run(
        _VOICE_ON
        + """
const before = { started: mic.started, stopped: mic.stopped };
pageMic(mic, true);
const own = { held: voiceLoop.held, stopped: mic.stopped - before.stopped };
pageMic(OTHER_MIC, true);
pageMic(mic, false);                            // closed for the other one
const both = voiceLoop.held;
pageMic(OTHER_MIC, false);
console.log(JSON.stringify({ own, both, held: voiceLoop.held, started: mic.started - before.started }));
"""
    )
    assert out["own"] == {"held": False, "stopped": 0}
    assert out["both"] is True
    assert out["held"] is False and out["started"] == 1


def test_a_dictation_dropped_as_voice_comes_on_under_other_audio_gets_its_mic_back() -> None:
    """Voice pressed while dictating here, with another session's reply being
    read.  That reply ends with the press, and the dictation is dropped for it.
    The recorder was still closing when the mic was due, so the start was
    refused, and its end passed for nothing of the loop's: the status read
    Listening with the mic shut."""
    out = _run(
        _VOICE_OFFERED
        + """
const other = otherPlays();
mic.recording = true;                           // begun with the mic button
voiceBtn.click();
const dropped = mic.synced[mic.synced.length - 1];   // busy: the real mic discards the clip
other.resolve({ reason: "cancelled", heard: [] });
await tick();
const asked = mic.started;                      // refused: the recorder is still closing
mic.recording = false;
mic.opts.onState("idle");                       // now it has closed
console.log(JSON.stringify({ dropped, asked, started: mic.started, status: voiceStatusEl.textContent }));
"""
    )
    assert out == {"dropped": True, "asked": 1, "started": 2, "status": "Listening\u2026"}


def test_a_dictation_that_becomes_the_first_clip_and_ends_empty_reopens_the_mic() -> None:
    out = _run(
        _VOICE_OFFERED
        + """
mic.recording = true;                           // begun with the mic button
voiceBtn.click();
const before = mic.started;
mic.recording = false;
mic.opts.onState("idle");                       // it ended with nothing to upload
console.log(JSON.stringify({ started: mic.started - before, state: voiceLoop.state }));
"""
    )
    assert out == {"started": 1, "state": "listening"}
