# Voice for Turnstone (a personal fork)

This is a personal fork of [turnstonelabs/turnstone](https://github.com/turnstonelabs/turnstone) that adds voice to the browser UI:

- **Read-aloud.** A speaker button on every reply. Text is cleaned up for speech first (units, numbers, code, Markdown), and long replies start playing in segments.
- **Dictation.** A microphone button on the composer, with optional auto-stop when you go quiet.
- **Voice mode.** A hands-free loop on the coordinator: listen, reply, speak, listen again. It has its own persona, short spoken replies, and spoken reports when background agents finish.
- **A Voice admin page.** Voices, speaking styles, playback speed, per-model pacing, text-cleanup rules and a pronunciation dictionary.

It is not an official Turnstone project, and the Turnstone maintainers have not reviewed most of it.

**The code is LLM-generated** (Claude Code, plus Turnstone working on itself), with tests and a human checking that it behaves correctly. Treat it as a working reference and a set of ideas, not as code ready to merge.

## Where the code is

This page is only a guide. **The code is not in the file list above**; it lives on its own branch.

- **[Browse the code](https://github.com/squibloads/turnstone_TTS/tree/feat/voice-safety)** (the `feat/voice-safety` branch, which contains everything)
- **[See only what this fork changes](https://github.com/squibloads/turnstone_TTS/compare/a937935d...feat/voice-safety)** compared with stock Turnstone
- **[Download it as a zip](https://github.com/squibloads/turnstone_TTS/archive/refs/tags/voice-2026-12-08.2.zip)** (the `voice-2026-12-08.2` snapshot)
- **[Read the voice documentation](https://github.com/squibloads/turnstone_TTS/blob/feat/voice-safety/docs/voice.md)**

Good places to start reading:

| File | What it does |
|---|---|
| [`turnstone/core/speech_text.py`](https://github.com/squibloads/turnstone_TTS/blob/feat/voice-safety/turnstone/core/speech_text.py) | Cleans reply text up for speech |
| [`turnstone/shared_static/tts_player.js`](https://github.com/squibloads/turnstone_TTS/blob/feat/voice-safety/turnstone/shared_static/tts_player.js) | Read-aloud player: segments, pacing, playback |
| [`turnstone/shared_static/stt_mic.js`](https://github.com/squibloads/turnstone_TTS/blob/feat/voice-safety/turnstone/shared_static/stt_mic.js) | Microphone capture and dictation |
| [`turnstone/shared_static/voice_loop.js`](https://github.com/squibloads/turnstone_TTS/blob/feat/voice-safety/turnstone/shared_static/voice_loop.js) | The hands-free listen, reply, speak loop |
| [`turnstone/core/voice_config.py`](https://github.com/squibloads/turnstone_TTS/blob/feat/voice-safety/turnstone/core/voice_config.py) | Voice settings and their validation |
| [`turnstone/console/static/voice.js`](https://github.com/squibloads/turnstone_TTS/blob/feat/voice-safety/turnstone/console/static/voice.js) | The Voice admin page |

## What it is not

- **Not a speech engine.** It sends text to a text-to-speech model and audio to a speech-to-text model that you provide. Any OpenAI-compatible endpoint works, hosted or local.
- **Browser only.** Audio goes through the microphone and speakers of the browser tab. There is no bridge to Discord, Slack or phone calls.
- **Not kept in step with upstream.** The code is built on one upstream commit (below) and is moved forward by hand from time to time.

## Try it

The branch `feat/voice-safety` holds everything. It is upstream `main` as of 2026-12-08 (commit `a937935d`, v1.9.4 plus 38 commits) with the voice work on top. The tag `voice-2026-12-08.2` is a fixed copy of it.

```bash
git clone --branch feat/voice-safety https://github.com/squibloads/turnstone_TTS
cd turnstone_TTS
docker compose build console
docker compose up
```

This is the same local stack as upstream's Docker quickstart, built from this branch: PostgreSQL, the console and ten server nodes. Building the image first, as a separate step, avoids a failure on some Docker versions where every service tries to build the same image at once.

Open https://localhost:8443 and create the first account when prompted; the first user gets full admin access.

**If you already run Turnstone from a clone on the same machine, stop here.** This stack uses the same Compose project name (`turnstone`) and ports, so it would take over your existing containers and database. Give it its own project name and port, for example `CONSOLE_HTTPS_PORT=18443 docker compose -p turnstone-voice up`, and do not point it at a database you want to keep: this branch adds its own migrations, and a database it has touched will not go back to stock Turnstone cleanly.

Then turn voice on:

1. **Models.** Add your chat model as usual. Add one model for speech synthesis (for example OpenAI `gpt-4o-mini-tts`, or a local Kokoro or vLLM-Omni endpoint) and one for transcription (a Whisper-style model).
2. **Models → Roles.** Set the text-to-speech role and the speech-to-text role to those two models. Each feature stays hidden until its role is set.
3. **Admin → Voice.** Set the voice name your speech model expects. Everything else has a working default.
4. **Use it.** The speaker button reads a reply. The microphone button dictates. On the coordinator, the Voice button starts a hands-free session.

`docs/voice.md` on the branch documents every setting.

## Branches

The work is a stack of 16 branches. Each one is built on the one above it in this table, so the last row contains everything. "Own diff" is what a branch adds over the one before it, tests and docs included (measured 2026-12-08).

| Branch | Adds | Own diff |
|---|---|---|
| `feat/tts-speakable-text` | Text clean-up before speech: units, numbers, symbols, code, Markdown | +806 / 7 files |
| `feat/tts-segmented-playback` | Long replies read in segments that start sooner; diagrams and media skipped | +1,702 / 5 |
| `feat/tts-every-message` | A read-aloud button on every finished reply | +344 / 7 |
| `feat/tts-coordinator` | Shared player module; read-aloud in coordinator sessions | +2,207 / 19 |
| `feat/stt-coordinator` | Shared microphone module; dictation in the coordinator composer | +2,377 / 16 |
| `feat/voice-admin-page` | Voice admin page: voices, speaking styles, playback speed | +6,759 / 41 |
| `feat/voice-tuning` | Pacing profiles per speech model, text-cleanup rules, docs | +10,398 / 33 |
| `feat/voice-persona` | Voice coordinator persona; per-turn agent cap; default agent model | +2,281 / 26 |
| `feat/voice-reports` | Spoken agent reports; auto-stop on silence (Silero VAD, vendored); read-aloud while the reply streams | +4,798 / 58 |
| `feat/voice-loop` | The hands-free loop and a voice-session launcher | +5,713 / 25 |
| `feat/voice-mic-mute` | Microphone on/off switch inside voice mode | +1,128 / 11 |
| `feat/voice-report-announce` | Announce finished agents in an idle voice session | +272 / 5 |
| `feat/voice-r6` | Voice-frame segmenter; host-path facts for agents | +2,720 / 20 |
| `feat/voice-r7` | Frame capture; slash commands in coordinator and voice sessions | +8,557 / 62 |
| `turnstone/1442-voice-open-preview` | Offer the preview tool in voice sessions | +132 / 7 |
| `feat/voice-safety` | Idle auto-mute; voice mode opens listening only for a fresh launch. **Top of the stack: use this one** | +1,001 / 15 |

## Checks

Every branch passes upstream's lint, type check and test suite, and the top branch also passes on PostgreSQL 17. `Fork CI` (`.github/workflows/fork-ci.yml` on this branch) runs those jobs by hand:

```
gh workflow run fork-ci.yml -f branches="feat/voice-loop feat/voice-safety"
```

Tests that already fail on the upstream commit underneath are listed in `.github/fork-ci/known-failures.txt` and left out, so a red job means this fork.

## Taking pieces from here

Any of it, in any form, is fine to take, rewrite or ignore. The lower branches are the most self-contained; from `feat/voice-tuning` up, each branch assumes everything below it. If you only want ideas, the text clean-up rules, the segmenter and the voice persona are the parts most likely to be useful elsewhere.

Please do not report problems with this code to upstream Turnstone: it is not theirs.

## License

Same as upstream: Apache License 2.0. The `LICENSE` file is on every code branch.
