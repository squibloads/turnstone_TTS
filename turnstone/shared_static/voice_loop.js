// ===========================================================================
//  turnstone hands-free voice loop — coordinator module
//
//  Owns the turn cycle for Voice mode:
//
//      off ──enable──▶ listening ──transcript──▶ thinking ──speech──▶ speaking
//        ◀──disable──┘     ▲                         │                 │
//                          └──── playback done + coordinator idle ────┘
//
//  DOM-free on purpose.  The coordinator pane supplies the microphone, the
//  send path and the status line, so the cycle is testable without a browser
//  and later reusable from another pane.  Half-duplex falls out of the states:
//  the mic is started only on entering `listening`; thinking, speaking and
//  transcribing all keep it closed, so playback is never captured.
//
//  The caller owns the two facts the loop cannot observe itself:
//    - onBusy(bool)        the coordinator's turn state (setBusy edges)
//    - onReplyStarted()    the reply's speech has begun (the player's run was
//                          created / played), moving thinking -> speaking
//  and forwards the player's run.done result to onPlaybackDone.  A run that
//  ended with `heard: []` is a reply with nothing to say, not a failure.
//
//  A turn can speak more than once (text, a tool call, more text), each time
//  through its own run.  Pass the run to both calls: onReplyStarted(run) and
//  onPlaybackDone(result, run).  The loop waits on the newest run it was told
//  about and ignores the end of any other, so an earlier segment finishing, or
//  a replaced run reporting `cancelled` late, cannot reopen the mic under the
//  audio playing now.  An end that names no run counts for the current one.
//
//  onMicState() is the bridge for the mic controller's onState callback: it
//  makes the short `transcribing` phase visible (and recovers `listening`
//  when a clip was discarded, failed or was empty).  It is additive to the
//  required surface; a pane that does not call it still runs the cycle,
//  because the transcript itself moves listening -> thinking.
//
//  stopListening() is called while the loop is still in the state it leaves.
//  In `transcribing` a clip of the loop's own is on its way and is to be
//  dropped; in any other state an upload is not the loop's.
//
//  setMuted(bool) is the user's mic switch inside the mode.  Muted, the loop
//  runs every turn exactly as before (replies and worker reports still play)
//  but never opens the mic: `listening` reports as `muted` instead.  That lets
//  the user talk to someone else while waiting for a job without the session
//  hearing it.  Only `disable()` clears it.
//
//  idleMuteMs (default 0 = never) mutes the loop itself after that long with
//  the mic open and nothing heard, through the same switch, then calls
//  onIdleMute().  A forgotten session is otherwise a live microphone that
//  will hear the next thing said in the room and send it as an instruction.
//  Only time the mic is actually open counts, and thinking, speaking or a mic
//  still waiting on a busy turn do not.  Speech restarts it: onSpeech() (the
//  mic's detector hears someone talking, at the start and while it goes on)
//  starts the count again, so the mute comes that long after the last speech
//  heard.  The count is never suspended: a sound that opened a clip which then
//  never ends would otherwise leave the mic open with no limit.
//  setTimer/clearTimer default to setTimeout/clearTimeout (injected in tests).
//
//  onManualPlayback(run) is for audio the loop did not start: the user pressed
//  a reply's speaker while the mode is on.  The mic has to be shut for that
//  playback all the same, so the loop waits on the run exactly as it waits on
//  a reply's.  The pane reports the run's end through onPlaybackDone(result,
//  run) as for any other run.
//
//  onOtherPlayback(run) / onOtherPlaybackDone(run) are for audio another
//  session on the page plays (a speaker pressed there).  It holds the mic shut
//  and nothing else: the turn keeps waiting on its own reply, so the end of
//  the other audio is never taken for the end of the reply, and the end of
//  the reply never opens the mic under the other audio.  A listening entry
//  made while it plays reports `waiting`, and its end is the edge that opens
//  the mic.
//
//  onOtherMic(open) is for another session's microphone: whether one is open,
//  because someone is dictating there.  Both would record the same sentence
//  and the loop would send its copy, so the mic is held shut in the same way.
//  A listening entry made meanwhile reports `waiting-mic`.  Unlike the audio
//  it costs no sentence spoken to this session before the other microphone
//  opened, as long as the detector has heard it: a clip in `transcribing` is
//  left alone, and one still recording is handed over with finishListening().
//
//  finishListening() ends the recording as its pause would and returns true if
//  speech has been heard in it.  With nothing heard it changes nothing and
//  returns false, and the loop drops the clip.  What becomes of a clip handed
//  over is known from onMicState() alone, so a pane that offers the one calls
//  the other.
//
//  claimVoiceMode() keeps the mode to one pane per page; see below.
// ===========================================================================

// One Voice mode per page.  Each pane has its own loop and its own mic
// controller, and a pane keeps running when another one is in front, so two
// panes in the mode would both record the same sentence and both send it.
// Every pane on a page imports this module once, which makes this the one
// place they can agree: a pane claims the mode as it turns it on, handing over
// a function that turns it off again, and the pane that held it is told to
// stop.  The claim returns its own release, for the pane to call when it
// turns the mode off itself; a release that is no longer current does nothing,
// so the pane that was just stopped cannot free the new holder's claim.
let _voiceModeHolder = null;

export function claimVoiceMode(release) {
  const previous = _voiceModeHolder;
  const holder = { release: typeof release === "function" ? release : null };
  // Recorded before the old holder is stopped: stopping runs that pane's own
  // turn-off, which gives back a claim it no longer holds.
  _voiceModeHolder = holder;
  if (previous && previous.release) {
    try {
      previous.release();
    } catch (_e) {
      // A pane that cannot stop (torn down mid-way) must not keep the mode
      // from the pane the user is in.
    }
  }
  return () => {
    if (_voiceModeHolder === holder) _voiceModeHolder = null;
  };
}

// The status strings live in the pane: this module only names the states.
export function createVoiceLoop(opts) {
  opts = opts || {};
  const startListening =
    typeof opts.startListening === "function" ? opts.startListening : () => {};
  const stopListening =
    typeof opts.stopListening === "function" ? opts.stopListening : () => {};
  const finishListening =
    typeof opts.finishListening === "function"
      ? opts.finishListening
      : () => false;
  const send = typeof opts.send === "function" ? opts.send : () => {};
  const setStatus = typeof opts.setStatus === "function" ? opts.setStatus : () => {};
  const onIdleMute = typeof opts.onIdleMute === "function" ? opts.onIdleMute : () => {};
  const idleMuteMs = Number(opts.idleMuteMs) > 0 ? Number(opts.idleMuteMs) : 0;
  const setTimer =
    typeof opts.setTimer === "function" ? opts.setTimer : (fn, ms) => setTimeout(fn, ms);
  const clearTimer =
    typeof opts.clearTimer === "function" ? opts.clearTimer : (t) => clearTimeout(t);

  let state = "off";
  // The coordinator's own turn state, mirrored from setBusy.  Completion of a
  // spoken turn is the AND of this and the player's run.done, in either order.
  let busy = false;
  // Whether this turn ever produced a speech run.  A turn that goes idle with
  // no run had nothing to say (empty reply, tool-only turn), so it must not
  // wait forever for a done that will never arrive.
  let replyRun = false;
  // The player's completion result for this turn, if it has arrived.
  let doneResult = null;
  // The speech run this turn is waiting on, as onReplyStarted named it.  Only
  // this run's end may finish the turn.
  let replyRef = null;
  // Set when a listening entry could not open the mic — the coordinator was
  // still mid-turn (a session reopened while another tab's turn ran).  The
  // idle edge completes that entry rather than making a second transition.
  let micPending = false;
  // The mic reported a recording and has not yet said where it went.  Only a
  // recording that then ends with no upload is restarted (see onMicState), so
  // a microphone that cannot open is never retried in a loop.  disable()
  // leaves it set: a recording still closing when the mode goes off and
  // straight back on reports its end late, and that end is what opens the mic
  // the new entry was refused.
  let micRecorded = false;
  // An empty recording was restarted and no clip has gone up since.  The next
  // empty one is not restarted: a microphone whose recordings keep ending
  // empty would be opened and closed for as long as voice mode is on.  Every
  // other listening entry clears it.
  let emptyRestarted = false;
  // The user's mic switch; see the header.  Independent of `state`.
  let muted = false;
  // The quiet-minute countdown, armed only while the mic is open.  `idleSeq`
  // lets a callback that was already queued when its timer was cleared see
  // that it is stale and do nothing.
  let idleTimer = null;
  let idleSeq = 0;

  function clearIdle() {
    idleSeq++;
    if (idleTimer !== null) clearTimer(idleTimer);
    idleTimer = null;
  }

  function armIdle() {
    clearIdle();
    if (!idleMuteMs) return;
    const seq = idleSeq;
    idleTimer = setTimer(() => {
      if (seq !== idleSeq) return;
      idleTimer = null;
      if (state !== "listening" || muted || micPending) return;
      setMuted(true);
      onIdleMute();
    }, idleMuteMs);
  }
  // The run another session on the page is playing, for as long as it plays.
  // It holds the mic shut whatever the turn is doing; see onOtherPlayback.
  let otherRun = null;
  // Whether another session's microphone is open.  It holds the mic shut in
  // the same way; see onOtherMic.
  let otherMic = false;

  function resetTurn() {
    replyRun = false;
    doneResult = null;
    replyRef = null;
  }

  // Every state change goes through here so the pane's status line can never
  // drift from the machine.  Entering listening deliberately bypasses the
  // same-state guard: the mic stopped for transcription (or an empty
  // transcript) is a fresh listening entry even though the state label did
  // not change, and it is the only place startListening may fire.  Callers
  // guard `off` themselves — enable() is the one entry that starts from it.
  //
  // startListening returns false when it could not open the mic; that refusal
  // is remembered, not retried in a loop, so a busy coordinator costs one
  // delayed start instead of a microphone fighting the turn.
  function enterListening(afterEmptyClip) {
    state = "listening";
    resetTurn();
    emptyRestarted = afterEmptyClip === true;
    if (muted) {
      micPending = false;
      setStatus("muted");
      return;
    }
    if (otherRun || otherMic) {
      // The mic waits for the other session's audio, or for its microphone.
      // onOtherPlaybackDone and onOtherMic(false) are the edges that open it.
      micPending = true;
      setStatus(otherRun ? "waiting" : "waiting-mic");
      return;
    }
    setStatus("listening");
    micPending = startListening() === false;
    if (micPending) clearIdle();
    else armIdle();
  }

  function enter(next) {
    if (state === "off") return;
    state = next;
    setStatus(next);
  }

  // Leaving the mic-open window (`listening` or `transcribing`) closes the
  // mic.  The mic stops its own recording to upload a clip, so this is usually
  // a no-op; it is the guarantee that a clip is never left recording into a
  // turn (half-duplex), and that a clip is discarded rather than sent.
  //
  // A mic that refused its start was never opened by this loop, so there is
  // nothing of the loop's to close.  A recording the user has begun with the
  // mic button in the meantime is theirs to end.
  function leaveListening() {
    if (state !== "listening" && state !== "transcribing") return;
    clearIdle();
    const opened = !micPending;
    micPending = false;
    if (opened) stopListening();
  }

  // A turn is over when playback reported done AND the coordinator is idle,
  // whichever lands last.  A turn that never started a reply run is over on
  // the idle edge alone: there is no audio to wait for.
  function maybeFinish() {
    if (state !== "thinking" && state !== "speaking") return;
    if (busy) return;
    if (doneResult) {
      enterListening();
      return;
    }
    if (!replyRun) enterListening();
  }

  function enable() {
    if (state !== "off") return;
    enterListening();
  }

  function disable() {
    if (state === "off") return;
    // Discard anything in flight: disabling the mode must never send a clip
    // the user had already walked away from.  After this the state is off, so
    // every later callback is ignored.
    clearIdle();
    stopListening();
    state = "off";
    busy = false;
    micPending = false;
    muted = false;
    otherRun = null;
    otherMic = false;
    resetTurn();
    setStatus("off");
  }

  // One final transcript per clip.  Only the listening/transcribing window
  // accepts it; text that arrives while a turn runs is ignored, never queued
  // (the mic should not have been open, and replaying it later would send a
  // stale turn).
  function onTranscript(text) {
    if (state !== "listening" && state !== "transcribing") return;
    // A clip that was still uploading when the user muted: they have turned
    // to someone else, so whatever it caught is not for this session.
    if (muted) return;
    // The mic is shut for another session's audio, so this is the clip that
    // was abandoned when that audio started.
    if (otherRun) return;
    // Shut for another session's microphone, the loop is owed no transcript in
    // `listening`: a clip handed over has moved it on to `transcribing`.  This
    // is a dictation from before the mode came on.
    if (otherMic && state === "listening") return;
    const trimmed = String(text == null ? "" : text).trim();
    if (!trimmed) {
      // Nothing was heard: reopen the mic instead of sending an empty turn.
      enterListening();
      return;
    }
    leaveListening();
    state = "thinking";
    resetTurn();
    setStatus("thinking");
    try {
      send(trimmed);
    } catch (_e) {
      // A throwing send (a degraded pane, a blocked composer) must not leave
      // the loop waiting for a reply that was never requested.
      enterListening();
    }
  }

  function onBusy(value) {
    if (state === "off") return;
    const next = !!value;
    if (next) {
      // A turn can start without this loop's transcript — a typed message, a
      // retry, another tab.  Close the mic before that turn can speak: this
      // is the half-duplex guarantee, and it also stops the recording rather
      // than letting it run under the reply.  A clip still uploading is
      // abandoned the same way: its transcript must not arrive later and
      // queue a stale turn behind this one.
      if (state === "listening" || state === "transcribing") {
        leaveListening();
        resetTurn();
        enter("thinking");
      }
      busy = true;
      return;
    }
    busy = false;
    // A listening entry made while the coordinator was busy could not open the
    // mic (the mic controller refuses then).  This is the edge that fulfils
    // it: clear the flag first so one entry costs one start, never a retry
    // loop, and remember a second refusal for the next idle edge.
    if (micPending && state === "listening") {
      // Not under another session's audio, nor beside its microphone: that
      // entry waits for its own edge.
      if (otherRun || otherMic) return;
      micPending = false;
      if (startListening() === false) micPending = true;
      else armIdle();
      return;
    }
    maybeFinish();
  }

  function onReplyStarted(run) {
    // Only a turn this loop is waiting on can start speaking.  A speaker press
    // has its own entry, onManualPlayback, which also covers the open mic.
    if (state !== "thinking" && state !== "speaking") return;
    // A later run in the same turn takes the turn over.  An end already
    // reported belongs to the run before it, so it is dropped: the mic stays
    // shut until this run has ended too.
    replyRun = true;
    replyRef = run;
    doneResult = null;
    if (state !== "speaking") enter("speaking");
  }

  // A speaker press inside the mode.  Mid-turn the run takes the turn's
  // speech over, as a later segment would: the press replaced whatever was
  // playing, so the end of the replaced run must not reopen the mic, and an
  // idle edge must wait for this playback.  From the mic-open window it closes
  // the mic first.  A clip in flight is dropped with it: the user turned to
  // listen, and what the mic caught after the press would be the read-aloud.
  function onManualPlayback(run) {
    if (state === "off") return;
    if (state === "listening" || state === "transcribing") {
      leaveListening();
      resetTurn();
    }
    replyRun = true;
    replyRef = run;
    doneResult = null;
    if (state !== "speaking") enter("speaking");
  }

  // Another session on the page started playing.  From the mic-open window
  // the mic is closed and the clip in flight dropped, as for a speaker press
  // here; the entry then waits.  Mid-turn nothing moves: the hold is found
  // when the turn is over and the mic would open.  A newer run replaces the
  // one held on, as starting it stopped the other.
  function onOtherPlayback(run) {
    if (state === "off") return;
    otherRun = run;
    if (state !== "listening" && state !== "transcribing") return;
    leaveListening();
    enterListening();
  }

  // That audio ended.  Only the run held on counts: one that was replaced
  // ends late, and its end is not the end of what is playing.
  function onOtherPlaybackDone(run) {
    if (otherRun !== run) return;
    otherRun = null;
    if (state === "listening") enterListening();
  }

  // Another session on the page opened its microphone, or shut it again.  In
  // `listening` this mic is closed.  A sentence it has recorded so far is
  // sent: it was spoken to this session, and its pause just had not run out.
  // The mic's report moves the loop on then.  A clip with nothing said in it
  // is dropped, and the entry waits.  A finished sentence (`transcribing`) is
  // still sent, and mid-turn nothing moves: either way the hold is found when
  // the mic would open next.
  function onOtherMic(open) {
    const next = !!open;
    if (state === "off" || next === otherMic) return;
    otherMic = next;
    // A mic the user switched off has nothing to close or to open, and its
    // status line stays.  Switching it on finds the hold.
    if (state !== "listening" || muted) return;
    if (otherMic) {
      if (!micPending && finishListening() === true) return;
      leaveListening();
    }
    enterListening();
  }

  function onPlaybackDone(result, run) {
    if (state !== "thinking" && state !== "speaking") return;
    // The end of a run the turn has moved on from says nothing about the audio
    // playing now.  With no run to compare (the caller named none, or the turn
    // has not started one) any end is the turn's, so the loop is never left
    // waiting on a pane that does not name its runs.
    if (run !== undefined && replyRef != null && run !== replyRef) return;
    const r = result || { reason: "finished", heard: [] };
    doneResult = r;
    // `cancelled` covers cancel(), a superseding run, an error and an
    // interrupted stop.  It still has to respect the busy edge: a turn that is
    // cancelled server-side settles a moment later, and reopening the mic
    // while it is still marked busy would only make the mic controller refuse
    // the start.
    maybeFinish();
  }

  // Mid-turn the switch only records the choice: the mic is already shut, and
  // the turn's own end (enterListening) honours it.  In the listening window
  // it acts at once — muting discards a clip in flight, unmuting opens the mic
  // (or defers to the idle edge, like any listening entry).
  function setMuted(on) {
    if (state === "off") return;
    const next = !!on;
    if (next === muted) return;
    muted = next;
    if (state !== "listening" && state !== "transcribing") return;
    if (muted) {
      clearIdle();
      stopListening();
      micPending = false;
      state = "listening";
      setStatus("muted");
      return;
    }
    if (busy) {
      // A turn is about to own the mic window; the busy edge moves to
      // thinking and the idle edge reopens the mic.
      state = "listening";
      setStatus("listening");
      micPending = true;
      return;
    }
    enterListening();
  }

  // The detector hears speech in the open mic.  The clip ends only after the
  // speech and a run of silence, so without this the countdown would run
  // through the sentence and discard it at the deadline.  Each report starts
  // the count again from the full time; the mic reports while the speech goes
  // on, so a long sentence is never cut.  The count is restarted, not held:
  // room noise the detector calls neither speech nor silence can keep a clip
  // from ever ending, and a held count would then never run out.
  function onSpeech() {
    if (state !== "listening" || muted || micPending) return;
    armIdle();
  }

  function onMicState(next) {
    if (state === "off") return;
    if (next === "recording") {
      micRecorded = true;
      return;
    }
    const recorded = micRecorded;
    micRecorded = false;
    // Checked after the flag: a recording that ends while the mic is muted
    // has still reported where it went.
    if (muted) return;
    if (next === "transcribing") {
      if (state === "listening") {
        clearIdle();
        enter("transcribing");
      }
      return;
    }
    if (next !== "idle") return;
    if (state === "transcribing") {
      // The clip was discarded or its upload failed: onTranscript is never
      // called for those, so this is the only edge that can bring the mic
      // back.  (The success path calls onTranscript first, which moves the
      // loop to thinking before the mic reports idle.)
      enterListening();
      return;
    }
    // A recording that ended with nothing to upload (an empty clip) reports
    // idle straight from recording: the mic is closed while the loop still
    // says listening, and no transcript will come to move it on.  One such
    // restart per listening entry (see emptyRestarted), except for a clip that
    // was handed over: no mic is opened beside the other one, and the status
    // line has yet to say that this one waits.
    if (state === "listening" && recorded && (otherMic || !emptyRestarted)) {
      enterListening(true);
    }
  }

  return {
    enable,
    disable,
    onTranscript,
    onBusy,
    onReplyStarted,
    onManualPlayback,
    onPlaybackDone,
    onOtherPlayback,
    onOtherPlaybackDone,
    onOtherMic,
    // Additive bridge for the mic's onState; see the header.
    onMicState,
    // Additive bridge for the mic's onSpeech; see idleMuteMs in the header.
    onSpeech,
    setMuted,
    get state() {
      return state;
    },
    get muted() {
      return muted;
    },
    // Whether another session's audio or microphone is holding the mic shut.
    get held() {
      return otherRun !== null || otherMic;
    },
  };
}
