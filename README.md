# Voice for Turnstone (a personal fork)

[Turnstone](https://github.com/turnstonelabs/turnstone) is a self-hosted system for running AI agents that use tools, with a browser UI. It already has basic voice in ordinary ("interactive") sessions: a microphone button for dictation and a play button on replies. This is a personal fork that extends that, and brings voice to "coordinator" sessions, where one agent hands work to others:

- **Read-aloud.** A speaker button on every reply. Text is cleaned up for speech first (units, numbers, code, Markdown), and long replies start playing in segments.
- **Dictation.** A microphone button on the composer, with optional auto-stop when you go quiet.
- **Voice mode.** A hands-free loop on the coordinator: listen, reply, speak, listen again. A voice session has its own persona with short spoken replies, and it offers you the results of finished background agents: the next time you speak, or on its own if you turn that on.
- **A Voice admin page.** Voices, speaking styles, playback speed, per-model pacing, text-cleanup rules and a pronunciation dictionary.

It is not an official Turnstone project, and the Turnstone maintainers have not reviewed most of it.

**The code is LLM-generated** (Claude Code, plus Turnstone working on itself), with tests and a human checking that it behaves correctly. Treat it as a working reference and a set of ideas, not as code ready to merge.

## Where the code is

This page is only a guide. **The code is not in the file list above**; it lives on its own branch.

- **[Browse the code](https://github.com/squibloads/turnstone_TTS/tree/feat/voice-safety)** (the `feat/voice-safety` branch, which contains everything)
- **[See only what this fork changes](https://github.com/squibloads/turnstone_TTS/compare/3f3adc8c...feat/voice-safety)** compared with stock Turnstone
- **[Download it as a zip](https://github.com/squibloads/turnstone_TTS/archive/refs/tags/voice-2026-12-23.zip)** (the `voice-2026-12-23` snapshot)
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

The branch `feat/voice-safety` holds everything. It is upstream `main` as of 2026-12-23 (commit `3f3adc8c`, v1.9.5 plus 10 commits) with the voice work on top. The tag `voice-2026-12-23` is a fixed copy of it.

**If you already run Turnstone from a clone on the same machine, read this first.** Both copies use the same Compose project name (`turnstone`), the same image name (`turnstone:local`) and the same ports, so the commands below would replace your image and take over your containers and database. To keep the two apart:

1. Log out of your own Turnstone in the browser, then stop its stack: `docker compose stop` in your clone. Both copies use the same address and, by default, the same sign-in secret, so this copy would accept your old sign-in and never ask you to create an account.
2. After cloning this fork, replace `turnstone:local` with `turnstone:voice` everywhere in its `compose.yaml`.
3. In the commands below, write `docker compose -p turnstone-voice` instead of `docker compose`.

This copy then has its own image and its own, empty database. To go back, log out of it, stop it, and start your own stack again. Do not point it at a database you want to keep: this branch adds its own migrations, and a database it has touched will not go back to stock Turnstone cleanly.

```bash
git clone --branch feat/voice-safety https://github.com/squibloads/turnstone_TTS
cd turnstone_TTS
docker compose build console
docker compose up
```

This is the same local stack as upstream's Docker quickstart, built from this branch: PostgreSQL, the console and ten server nodes. Building the image first, as a separate step, avoids a failure on some Docker versions where every service tries to build the same image at once.

Open https://localhost:8443. The browser warns about the certificate, because the stack makes its own; accept it for this address. Create the first account when prompted; the first user gets full admin access.

Then turn voice on:

1. **Admin → Models.** Add your chat model with **+ Add Model**. Then add one model for speech synthesis (for example OpenAI `gpt-4o-mini-tts`, or a local Kokoro or vLLM-Omni endpoint) and one for transcription (a Whisper-style model).
   - For a model server on this same machine, write `host.docker.internal` instead of `localhost` in the Base URL, because Turnstone runs in containers. On Linux, that server must also listen on more than `127.0.0.1`.
   - If a model's name does not show what it does (`kokoro`, for example), tick **Speech (TTS)** or **Transcription (STT)** among its capabilities, or the next step will not offer it.
   - When all the models are in, press **Sync to Nodes** on the same page. Until you do, the server nodes, which run ordinary sessions and background agents, do not have them.
2. **Admin → Models → Roles.** Set the text-to-speech role and the speech-to-text role to those two models. Each feature stays hidden until its role is set.
3. **Admin → Voice.** Set the voice name your speech model expects. For hands-free use, also turn on **Stop dictation automatically when you stop talking**: without it, a spoken turn ends only when you press the microphone button. Then reload the page. The other settings have working defaults.
4. **Use it.** The speaker button reads a reply. The microphone button dictates. For a hands-free session, choose **Voice** when you start a new session.
   - Talking needs no clicks, but starting a background agent waits for your approval on the screen, and so do that agent's commands, web searches, page fetches and file changes. **Approve all** stops the questions about that tool for the rest of that one session. An agent's prompt has that button only in the agent's own session (click the agent's name to open it).
   - **Enable Smart Approvals** under **Admin → Judge** (off by default) lets a model approve the calls it judges safe. Unless you choose a judge model, that is the session's own model. It approves only when it is at least 95% confident (`confidence_threshold` on the same page), so starting an agent may still ask.
   - In a coordinator session that is already open, the **Voice** button turns on the hands-free loop, but without the voice persona and its agent reports.

`docs/voice.md` on the branch documents every setting.

## Branches

The work is a stack of 16 branches. Each one is built on the one above it in this table, so the last row contains everything. "Own diff" is what a branch adds over the one before it, tests and docs included (measured 2026-12-23).

| Branch | Adds | Own diff |
|---|---|---|
| `feat/tts-speakable-text` | Text clean-up before speech: units, numbers, dates, versions, symbols, abbreviations, custom pronunciations | +806 / 7 files |
| `feat/tts-segmented-playback` | Long replies read in segments that start sooner; code blocks and diagrams become a short spoken marker, images and media are skipped | +1,702 / 5 |
| `feat/tts-every-message` | A read-aloud button on every finished reply | +344 / 7 |
| `feat/tts-coordinator` | Shared player module; read-aloud in coordinator sessions | +2,207 / 19 |
| `feat/stt-coordinator` | Shared microphone module; dictation in the coordinator composer | +2,377 / 16 |
| `feat/voice-admin-page` | Voice admin page: voices, speaking styles, playback speed | +6,746 / 41 |
| `feat/voice-tuning` | Pacing profiles per speech model, text-cleanup rules, docs | +10,398 / 33 |
| `feat/voice-persona` | Voice coordinator persona; per-turn agent cap; default agent model | +2,345 / 27 |
| `feat/voice-reports` | Spoken agent reports; auto-stop on silence (Silero VAD, vendored); read-aloud while the reply streams | +4,907 / 68 |
| `feat/voice-loop` | The hands-free loop and a voice-session launcher | +5,713 / 25 |
| `feat/voice-mic-mute` | Microphone on/off switch inside voice mode | +1,128 / 11 |
| `feat/voice-report-announce` | Announce finished agents in an idle voice session | +272 / 5 |
| `feat/voice-r6` | Voice-frame segmenter; host-path facts for agents | +2,759 / 23 |
| `feat/voice-r7` | Frame capture; slash commands in coordinator and voice sessions | +8,559 / 62 |
| `turnstone/1442-voice-open-preview` | Offer the preview tool in voice sessions | +133 / 7 |
| `feat/voice-safety` | Idle auto-mute; voice mode opens listening only for a fresh launch. **Top of the stack: use this one** | +1,001 / 15 |

## Checks

Every branch passes upstream's lint, type check and test suite (Python 3.14, Node 26), and the top branch also passes on PostgreSQL 17. `Fork CI` (`.github/workflows/fork-ci.yml` on this branch) runs those jobs by hand:

```
gh workflow run fork-ci.yml -f branches="feat/voice-loop feat/voice-safety"
```

Tests that always fail on the upstream commit underneath would be listed in `.github/fork-ci/known-failures.txt` and left out; right now there are none. A red job therefore usually means this fork, but a few of upstream's own tests fail now and then on a busy machine, so run it again before you conclude anything.

## Taking pieces from here

Any of it, in any form, is fine to take, rewrite or ignore. The lower branches are the most self-contained; from `feat/voice-tuning` up, each branch assumes everything below it. If you only want ideas, the text clean-up rules, the segmenter and the voice persona are the parts most likely to be useful elsewhere.

Please do not report problems with this code to upstream Turnstone: it is not theirs.

## License

Same as upstream: Apache License 2.0. The `LICENSE` file is on every code branch. From `feat/voice-reports` up, the code also contains a third-party speech detector (Silero VAD, with vad-web and onnxruntime-web); its licenses are in `THIRD-PARTY-NOTICES`.
