# Voice

Admin › Voice configures speech in both directions: **dictation**
(speech-to-text) turns microphone audio into text, and **read-aloud**
(text-to-speech) synthesizes assistant replies. The page also owns the text
cleanup that runs before synthesis, the per-model pacing that shapes how a
reply is read, the voice dictionary, and the speaking styles offered beside
the speaker button.

The page requires the `admin.settings` permission, the same as the Settings
tab. Every control writes an `audio.*` setting, so a saved change applies to
the next request without a restart. Pacing, playback speed and the dictation
auto-stop settings are the exception: the browser reads them with the rest of
its voice configuration, so they reach recordings and replies started after a
page reload.

## Overview

### The Voice tabs

| Tab | What it edits |
|-----|---------------|
| **Settings** | Dictation and read-aloud settings, and the active TTS alias's pacing, structure and clip profile. |
| **Text cleanup** | The built-in rule groups, custom rewrite rules, and a live preview of the cleaned text. |
| **Dictionary** | Terms read-aloud should say differently and phrases dictation should spell your way, plus the built-in terms. |
| **Styles** | Named delivery instructions (for example "Professional" or "Social") offered beside the speaker button. |

The two model aliases are not on this page: they are **Models → Roles**
fields. Everything else is stored in `audio.*` settings and documented below.

### Read-aloud flow

1. The reply is rendered in the conversation.
2. The player turns the displayed reply into **clips**, using the active TTS
   model's profile: headings, paragraphs, blockquotes and table rows become
   their own clips, a list is one clip by default, fenced code becomes a
   marker, diagrams become a marker, and images, SVG, video and audio are
   skipped. Short inline code is spoken; longer inline code becomes the same
   marker.
3. For each clip, the server cleans the text (rule groups → custom rewrite
   rules → dictionary, see [Order of operations](#order-of-operations)) and
   sends it to the TTS model with the chosen speaking style, if the model
   accepts one.
4. The browser plays the clips in order, pausing between them as the profile
   says, at the configured [playback speed](#playback-speed) with pitch kept.
   The next clip is requested while the current one plays.

### Dictation flow

1. The microphone records a short clip and posts it to the Speech-to-text
   role.
2. The request carries `audio.stt_prompt`, plus the dictionary's terms when
   `audio.stt_dictionary_hint` is on. Whisper-style models use that prompt as
   vocabulary context; models that ignore a prompt are unaffected.
3. The transcript is inserted into the composer. A complete transcript also
   gets the dictionary's "also hears" correction when
   `audio.stt_dictionary_correct` is on; the composer's live streamed
   dictation inserts deltas as they arrive and is not rewritten.
4. Dictation never passes through the read-aloud cleanup.

### Order of operations

Read-aloud cleanup is server-side and model-agnostic. By the time it runs,
the browser has already cut the reply into clips and planned the pauses from
the active model's profile ([Pacing profiles](#pacing-profiles)). A pause
never changes the words. The profile does decide where one clip ends and the
next begins, and the steps below see one clip at a time: with
`pause_list_item_ms` above 0 each list item starts a clip of its own, and with
`table_cell_joiner` set to `pause` so does each table cell. That clip is not
always the item or the cell alone: a short line of ordinary text just before
it (a heading or a lead-in under `clip_min_chars`) is folded into it, and text
longer than `clip_max_chars` is split, so a rule can meet a heading together
with the first item, or only part of a long one. A short item or cell is not
folded into the next: it stays a clip of its own. The profile's structure
fields also decide what text reaches the speech model: code and diagrams
become their markers, and the cells of a table row are joined with a comma or
a semicolon unless the joiner is `pause`. A reply read aloud while it streams
is cut from its text instead, and these clip rules do not apply to it: see
[Streaming read-aloud](#streaming-read-aloud). For each clip, in this order:

1. **Built-in rule groups** ([Rule groups](#rule-groups)) rewrite symbols,
   units, dates, versions, file names and abbreviations. A group the operator
   switched off is skipped.
2. **Custom rewrite rules** ([Custom rewrite rules](#custom-rewrite-rules))
   run top to bottom, each on the output of the previous one.
3. **The pronunciation pass** replaces whole words in one left-to-right pass.
   Later sources win: built-in terms, then the legacy
   `audio.tts_pronunciations` lines, then dictionary entries. The longest term
   is tried first, and a replacement is never rescanned.

These steps happen only while `audio.tts_normalize` is on
([the master switch](#text-cleanup-master-switch)). Pacing happens on every
reply.

Two consequences are worth knowing. Rules see **displayed text**, not
Markdown: code and diagrams are already markers, table cells are already
joined, and link URLs and image sources are not present. And rules see **one
clip at a time**, so a `find` that spans two clips never matches.

## Settings

The Settings tab groups the settings by direction. Each row's **?** opens its
help text and a **learn more** link to the matching section of this page.

### Dictation

#### Speech-to-text model role

`audio.stt_model_alias` · default empty (dictation disabled) · set in
**Models → Roles**

The registered model alias that transcribes microphone audio. It is also the
preferred transcript for audio attachments. Point it at a transcription model
(Whisper-style) or an audio-capable omni model; the role picker only offers
audio-capable aliases — one that declares `supports_transcription`, an omni
model with `supports_audio_input`, or a model name it recognises as a
transcription model. Empty disables the microphone; audio attachments then
fall back to the Perception role if one is configured.

Change it when you are enabling dictation or moving transcription to a
different backend. The role is model-agnostic: no voice setting names a
specific backend.

#### Transcription prompt

`audio.stt_prompt` · default empty · free text

Optional text sent as the OpenAI transcription `prompt` parameter. Use it for
domain vocabulary, product names and acronyms that the backend mishears. Some
instruction-style ASR models also expect an instruction here; others ignore
the field.

Set it when a handful of terms are consistently wrong. For a growing word
list, prefer the Dictionary tab: its hint is appended after this prompt and is
capped so it cannot crowd the model's short prompt window. Leave the field
empty for a backend that ignores prompts.

#### Dictionary hint for dictation

`audio.stt_dictionary_hint` · default on · boolean

Appends the dictionary's terms to the transcription prompt as a short
`Vocabulary: …` list. Terms are deduplicated case-insensitively and added only
while the whole hint stays within 400 characters, so a long dictionary does
not push out the operator's prompt.

Keep it on for Whisper-style backends. Turn it off for a backend that ignores
or rejects prompts, or when the vocabulary list is crowding out
`audio.stt_prompt`. Turning it off does not disable
[transcript correction](#transcript-correction).

#### Transcript correction

`audio.stt_dictionary_correct` · default on · boolean

After a complete transcript is returned, replaces every dictionary `also_hears`
phrase with that entry's term. Matching is whole-phrase and case-insensitive,
any run of whitespace inside the phrase matches, the longest phrase is tried
first, and a replacement is not rescanned. It runs on the transcript, so it
works with every STT backend.

Turn it off if a phrase listed under "also hears" is also ordinary speech you
want left alone. Live streamed dictation inserts deltas as they arrive and is
not rewritten by this setting.

### Read aloud

#### Text-to-speech model role

`audio.tts_model_alias` · default empty (read-aloud disabled) · set in
**Models → Roles**

The registered model alias that synthesizes assistant speech. Point it at a
speech-synthesis backend (for example an OpenAI `gpt-4o-mini-tts` alias or a
local vLLM-Omni or Kokoro endpoint). Empty disables the speaker affordance.

Change it when you are enabling read-aloud or moving synthesis to a different
backend. The alias also selects the pacing profile: switching roles switches
profiles automatically.

#### Voice identifier

`audio.tts_voice` · default `alloy` · free text

The voice name passed to the TTS backend. OpenAI voices include `alloy`,
`echo`, `fable`, `onyx`, `nova` and `shimmer`; local backends define their own
names. An empty value falls back to `alloy`.

Change it when the configured voice is wrong, unavailable, or another voice
suits the team better. The right value comes from the model's own
documentation; Turnstone cannot validate it because voice names are
backend-specific.

#### Speech request limits

These are fixed, not settings. One speech request carries at most 8,000
characters; a longer one is refused with an error. The node gives the backend
80 seconds for one clip, in a single attempt, and the console waits up to 90
seconds for the node's answer, so the node reports its own error first. Each
node, and the console for coordinator replies, synthesizes at most two clips at
once and answers a third with "busy" and a retry hint. With the default
profile a request is one short clip, so none of these bind on normal replies.

#### Text cleanup master switch

`audio.tts_normalize` · default on · boolean

When on, every read-aloud request passes through the cleanup pipeline:
built-in rule groups, custom rewrite rules, built-in terms, legacy
pronunciations and the voice dictionary. When off, the clip text is sent to
the model unchanged.

Turn it off for non-English replies or a backend that already normalizes
numbers and symbols itself. It is the single switch for
[Text cleanup](#text-cleanup); the tab still previews with it off so an
operator can see the effect before enabling it.

#### Default speaking style

`audio.tts_style` · default empty (no instruction) · a style name from
`audio.tts_styles`

The style used when a read-aloud request names none. An empty name, an unknown
name, a style with no instruction, or a model without the
[Speaking styles capability](#the-speaking-styles-capability) all mean no
instruction is sent.

Set it when most replies should use one delivery and the model accepts
instructions. Leave it empty to make the per-reply picker the only source of
style, or when the model ignores instructions. Matching is case-insensitive.

#### Legacy pronunciations

`audio.tts_pronunciations` · default empty · one `word = respelling` per line

The original line-based pronunciation editor, still supported. Matching is
whole-word and case-insensitive; the respelling is plain words, which works on
every model. Blank lines and lines beginning with `#` are ignored, at most 200
entries are used, and keys and respellings are capped at 100 characters. A
later duplicate line wins.

The [Dictionary](#dictionary) supersedes this field and applies after it, so a
dictionary entry for the same term wins. Use the pronunciations field only for
an old configuration you have not migrated; the Dictionary tab offers a
one-click import.

### Settings with their own sections

These read-aloud settings are edited on the other tabs or documented in their
own section:

| Setting | Default | What it does | When to change it | Details |
|---------|---------|--------------|-------------------|---------|
| `audio.tts_playback_rate` | `1.0` | Plays every clip faster or slower in the browser, pitch kept. | Even out a model that speaks noticeably slowly or quickly. | [Playback speed](#playback-speed), 0.5–2.0 |
| `audio.tts_profiles` | `{}` | Per-alias clip boundaries, pauses, and table/code handling. | A new TTS model sounds wrong at headings, tables or clip edges. | [Pacing profiles](#pacing-profiles), max 20 |
| `audio.tts_rewrite_rules` | `[]` | Find/replace rules run after the groups. | A term or format the groups do not cover is read badly. | [Custom rewrite rules](#custom-rewrite-rules), max 100 |
| `audio.tts_cleanup_disabled` | `[]` | Built-in groups switched off. | One group misfires on your text. | [Switching a group off](#switching-a-group-off) |
| `audio.tts_builtin_terms_off` | `[]` | Built-in respellings switched off. | A shipped respelling is wrong for your team. | [Built-in terms](#built-in-terms) |
| `audio.voice_dictionary` | `[]` | Read-aloud respellings and dictation corrections. | A term is mispronounced or mistranscribed. | [Dictionary](#dictionary), max 200 |
| `audio.tts_styles` | Professional, Social, Plain | Named delivery instructions. | The model accepts instructions and you want a different delivery. | [Styles](#styles), max 20 |
| `audio.tts_stream` | `false` | Reads a reply aloud while it is still being written. | A voice session should speak each sentence as it completes. | [Streaming read-aloud](#streaming-read-aloud) |

## Pacing profiles

A pacing profile decides how a reply is cut into clips and how long the player
pauses between them. It applies in the browser, so it changes what the
listener hears without changing what the model synthesizes.

Profiles are **per TTS model alias**. The player asks for the profile of the
alias the TTS role resolves to, and switching the role switches profiles.
Models differ most at exactly these points: one barely pauses at a paragraph,
another adds its own gap, one reads a table as a wall of numbers, another needs
short requests. A profile is the place to absorb those differences.

Settings → Pacing, Structure and Clips edit the active alias's profile.

### How profiles are stored

`audio.tts_profiles` is a JSON object keyed by TTS model alias:

```json
{
  "tts-qwen": {"pause_paragraph_ms": 250, "clip_max_chars": 400},
  "tts-piper": {"pause_heading_ms": 400, "code_marker": ""}
}
```

Only the fields a profile sets are stored; a field it never set reads its
default, so a later change to a default reaches every profile that left it
alone. An alias with no profile behaves exactly like a profile with no fields:
the defaults below. At most 20 profiles are kept; an alias is at most 100
characters. `clip_min_chars` must be smaller than `clip_max_chars`.

### Pacing

Silence is added after the clip that ends with the construct, before the next
one starts.

| Field | Default | Range | What it does |
|-------|---------|-------|--------------|
| `pause_heading_ms` | `600` | 0–5000 ms | Silence after an H1–H6 heading. Raise it when sections run together; lower it when the model already pauses after short lines. 400–800 suits most voices. |
| `pause_paragraph_ms` | `500` | 0–5000 ms | Silence after a paragraph or blockquote. Models differ most here. Lower it for a model that adds its own gap. |
| `pause_table_row_ms` | `150` | 0–5000 ms | Silence between table rows. Short on purpose, so a table sounds like a list rather than a speech. 0–300 is the usual range. |
| `pause_code_ms` | `400` | 0–5000 ms | Silence after a code or diagram marker, so the marker does not run into the next sentence. |
| `pause_list_item_ms` | `0` | 0–5000 ms | `0` reads a whole list as one clip with full stops between items, which sounds natural on most models. Above 0, each item is its own clip followed by this pause; use it when items blur together. |

### Structure

Structure fields decide what text reaches the model for tables, code and
diagrams.

| Field | Default | Choices / range | What it does |
|-------|---------|-----------------|--------------|
| `table_cell_joiner` | `comma` | `comma`, `semicolon`, `pause` | What goes between the cells of a row. `comma` sounds most natural; `semicolon` gives a longer breath; `pause` makes each cell its own clip with the table-row pause between them (slowest). |
| `table_header_mode` | `row` | `row`, `prefix`, `skip` | How the header row is read. `row` reads it like any other row; `prefix` says each cell's header before it ("Name: Ryan, Speed: 1.4"), which makes wide tables understandable; `skip` leaves it out when it only repeats the obvious. |
| `inline_code_max_chars` | `40` | 0–500 chars | Inline code this long or longer is replaced by the code marker; shorter code is spoken. Lower it when commands read aloud become noise. |
| `code_marker` | `Code omitted.` | up to 60 chars | Said in place of a fenced code block or long inline code. Empty skips code silently. |
| `diagram_marker` | `Diagram omitted.` | up to 60 chars | Said in place of a rendered diagram (mermaid or SVG). Empty skips diagrams silently. |

### Clips

Clip fields decide where one speech request ends and the next begins.

| Field | Default | Range | What it does |
|-------|---------|-------|--------------|
| `clip_min_chars` | `20` | 0–200 chars | Lines shorter than this fold into the next clip instead of becoming a request of their own. Some models clip or mispronounce very short inputs; raise it if one-word lines sound cut off. |
| `clip_max_chars` | `600` | 100–4000 chars | Longest text per request; longer text splits at a comma or space. Smaller clips start playing sooner; larger ones keep intonation across sentences. 300–800 suits most models. |
| `max_clips` | `200` | 1–1000 clips | Clips read per reply before reading stops with a notice in the player. Stops a huge reply (a 500-row table) from queuing hundreds of requests. |

### Tuning pacing for a new TTS model

Work through this once per new TTS alias; it takes a few minutes and saves
guessing later.

1. **Point the role at the model.** In Models → Roles, set
   `audio.tts_model_alias` to the alias. Read-aloud now uses that model and its
   profile.
2. **Read a calibration reply.** Paste this into a chat, then press the
   speaker button on the reply. It deliberately contains every construct the
   profile controls:

   ````markdown
   ## Cache warm-up

   The warm-up script primes the cache before the first request. A cold start
   usually takes 10-20 seconds.

   | Step | Command | Expected |
   |------|---------|----------|
   | Prime | `warmup --all` | 200 OK |
   | Verify | `warmup --check` | cache hit |

   1. Run the primer.
   2. Watch the log.
   3. Read the first reply.

   ```bash
   warmup --all --verbose
   ```

   Done.
   ````

3. **Listen for the symptom, change one field.** Use the table below. Change
   one field at a time and replay the same reply so the difference is the field
   and not the text.
4. **Save, then reload.** The player reads the profile with the rest of its
   read-aloud configuration. If a change does not reach the next reply, reload
   the page and play again.
5. **Keep the profile small.** Store only what differs from the defaults. The
   next reader of the setting can then tell what was tuned and why.

| What you hear | Field to change | Direction |
|---------------|-----------------|-----------|
| Sections run together; no breath after a heading | `pause_heading_ms` | Raise (400–800 first) |
| Long silences after short headings | `pause_heading_ms` | Lower |
| Paragraphs run together | `pause_paragraph_ms` | Raise |
| Gaps feel doubled; the model pauses on its own | `pause_paragraph_ms` | Lower |
| A table sounds like a speech | `table_cell_joiner` | `comma`, then `semicolon` |
| Table cells blur together | `table_cell_joiner` | `pause` (slowest) |
| A wide table is impossible to follow | `table_header_mode` | `prefix` |
| The header row repeats obvious labels | `table_header_mode` | `skip` |
| Code reads as punctuation soup | `inline_code_max_chars` | Lower; set `code_marker` |
| "Code omitted" runs into the next sentence | `pause_code_ms` | Raise |
| A diagram marker runs into the next sentence | `pause_code_ms` | Raise |
| List items blur together | `pause_list_item_ms` | 200–400 |
| A list sounds choppy | `pause_list_item_ms` | `0` |
| One-word lines sound cut off or mispronounced | `clip_min_chars` | Raise |
| The first audio takes too long to start | `clip_max_chars` | Lower |
| Intonation breaks between sentences | `clip_max_chars` | Raise |
| A huge reply stops with a notice | `max_clips` | Raise (each clip is one request) |

If a model mangles a particular word rather than the pacing, that is a
Dictionary problem, not a profile problem.

## Text cleanup

Text cleanup runs on the server for every clip, before synthesis, and works
the same for every TTS model. The Text cleanup tab edits it in two layers:

- **Rule groups** — the built-in, model-agnostic rewrites for symbols, units,
  dates, versions and the like.
- **Custom rewrite rules** — your own find-and-replace rules, run after the
  groups.

Both are gated by the [text cleanup master switch](#text-cleanup-master-switch)
(`audio.tts_normalize`). The preview always runs, even when the master switch
is off, so an operator can see the effect before turning it on.

### Rule groups

Every group is on while the master switch is on. The table is display order;
the engine's internal order is fixed so that, for example, phone numbers and
dates are recognized before ranges and units.

| Group id | What it rewrites | Example input |
|----------|------------------|---------------|
| `phone_numbers` | Ten-digit numbers, read digit by digit | `Call 303-555-0142` |
| `dates` | ISO dates and year-months | `Shipped 2026-10-16` |
| `file_names` | The dot before a known file extension | `Edit config.yaml` |
| `versions` | Dotted versions with three or more parts | `Upgrade to v1.8.5` |
| `symbols` | `~`, `→`, `≈`, `±`, `%` and `×` between numbers | `~5 users, a -> b, 50%` |
| `dimensions` | Sizes written NxM | `A 1024x768 screen` |
| `units` | Size, time, rate and frequency units after a number | `120ms, 32GB, 300W` |
| `seconds_decades` | "90s" as seconds unless it reads as a decade | `the 90s vs a 90s timeout` |
| `ranges` | Number ranges | `Takes 10-20 minutes` |
| `abbreviations` | `e.g.`, `i.e.`, `etc.`, `vs.` | `e.g. this, i.e. that` |
| `identifiers` | `snake_case` names read as words, known acronyms spelled out | `Check user_id and aid_kit` |

Groups deliberately leave ambiguous text alone. A two-digit-year dotted date
still reads as a version, `16.10.2026` is not reordered, and an ambiguous token
such as `8k` is untouched. That is a design choice, not a gap in the group:
guessing wrong is worse than reading the raw text.

### Switching a group off

Each group has a switch in the Text cleanup tab. The page stores the switched
off ids in `audio.tts_cleanup_disabled`, a JSON list:

```json
["versions", "seconds_decades"]
```

A switched-off group is skipped; every other group keeps running. Unknown ids
in the stored list are ignored, so a value left over from an older release
cannot break cleanup. Turning the master switch off skips every group at once.
Use a group switch when one rewrite misfires on your text (for example a model
that already reads version numbers well), not as a general off switch.

### Custom rewrite rules

A rule has five fields:

| Field | Meaning |
|-------|---------|
| `find` | Required. The text or pattern to match, at most 500 characters. |
| `regex` | `false` (default) for plain text, `true` for a Python regular expression. |
| `replace` | The replacement, at most 500 characters. An empty replacement **deletes** the match. |
| `test` | The rule editor's test line, kept with the rule as its example, at most 500 characters. |
| `enabled` | A disabled rule stays in the list but is skipped. |

Rules run **top to bottom**, after the built-in groups and before the
dictionary. At most 100 rules are stored. A rule that does not compile is
rejected when you save, with the position of the error, rather than being
stored and failing later.

#### Plain text or regular expression

A **plain-text** rule is what most operators want. It matches the find text
literally, whole-word and ignoring case, and any run of whitespace inside the
find text matches any run of whitespace:

| Find | Matches | Does not match |
|------|---------|----------------|
| `k8s` | `k8s`, `K8s`, `K8S` | `k8sctl`, `my-k8s` |
| `pull request` | `pull request`, `pull  request` | `pull requests` |

The replacement is literal too: `\1`, `$1` and regex syntax have no special
meaning in a plain-text rule. Symbols are literal, so `w/o` is a valid find.

A **regex** rule uses Python's `re` syntax. It is case-sensitive unless the
pattern starts with `(?i)`. Capture groups work in the replacement: `\1` (or
`\g<1>`) inserts the first group and `\g<name>` inserts a named group. A
pattern that matches the empty string, such as `x*`, is rejected, because it
would insert the replacement between every character. A pattern that matches
no characters only at certain places is allowed and inserts the replacement
at each of them: `(?<=\d)(?=km)` with a space as the replacement turns `5km`
into `5 km`. One that does so at every place, such as `(?<=.)`, is not caught;
the test line shows what a rule does. A malformed pattern, or a replacement
that references a group the pattern does not have, is rejected on save.

A regex rule runs on the server for every clip, and Python's `re` has no time
limit. Nothing checks how long a pattern takes. A pattern that nests one
repeat inside another, such as `(\w+\s?)+:`, doubles its work with each extra
character: one ordinary sentence can keep it busy for minutes, and the server
answers nothing else while it runs. Keeping each repeat outside any other
repeat avoids the commonest case and is not enough on its own: alternatives
that overlap, followed by something that can fail to match, such as
`(a|a)+$`, double the work the same way, and repeats side by side, such as
`\w*\w*\w*x`, take seconds on a run of a few hundred letters or digits with
no space in it, such as a key or a hash.

The rule's test line runs the pattern on this server as well. It shows what a
rule does, not that the rule is fast: a line of a few words passes a pattern
that hangs on a full clip, and a long test line with a slow pattern stalls the
console itself. Time a pattern you are unsure of somewhere else first, on text
as long as a clip (600 characters by default) that almost matches.

#### What the rules see

Rules see the **displayed text of one clip**, not the Markdown source and not
the whole reply:

- Code blocks and diagrams have already become their markers, and table cells
  have already been joined per the profile.
- Link labels are present; link URLs, image sources, raw HTML and rendered
  math's hidden accessibility text are not spoken and cannot be matched.
- A clip boundary falls between constructs, so a `find` cannot span two
  headings, a heading and the paragraph below it, or two table rows.
- The rule groups have already run. While `identifiers` is on, `user_id` has
  already become `user ID`, so a rule (or dictionary entry) written for the
  snake_case form never matches; match the spoken form, or switch the
  `identifiers` group off.

If a rule must see a construct the player removes, change the profile (for
example the code marker) or handle the text before it reaches the player;
cleanup runs too late for that.

#### Order and limits

- Rules run after every enabled group; disabling a group lets a rule see the
  text that group would have changed.
- Within the list, order is the rule order. Put a broad rule after the narrow
  rule it would otherwise pre-empt.
- A disabled rule keeps its position, so re-enabling it restores the original
  order.
- Limits: 100 rules, 500 characters for `find`, `replace` and `test`.
- Only enabled rules run. Rules never run on dictation.

#### Copy prompt for your AI

**Copy prompt for your AI** copies a ready-made prompt to the clipboard that
describes the rule format — plain text versus regex, the fields, the limits —
and asks an assistant to turn a description of what should be spoken into
rules. Paste the answer back into the editor, check each rule's test line and
the preview, then save. Treat generated rules as drafts: the preview is the
authority on what a rule actually does to your text.

### Worked examples

#### A ticket id

A ticket id such as `DT-1412` is read as "D T one thousand four hundred
twelve" or skipped entirely, depending on the voice. Match it with a regex
rule and spell the letters:

| Field | Value |
|-------|-------|
| `find` | `\bDT-(\d+)\b` |
| `regex` | on |
| `replace` | `D T \1` |
| `test` | `Merged DT-1412 into main.` |

`\b` anchors the id at word boundaries, `(\d+)` captures the number, and `\1`
puts it back. The preview should show `Merged D T 1412 into main.` Use the
same shape for other prefixes (`ABC-123` → `A B C \1`) or add a case flag
(`(?i)\bdt-(\d+)\b`) if ids appear in either case.

#### A plain abbreviation

A team that says "kubernetes" but writes `k8s` needs no regex at all:

| Field | Value |
|-------|-------|
| `find` | `k8s` |
| `regex` | off |
| `replace` | `kubernetes` |
| `test` | `Deploy to k8s, then check K8s again.` |

Plain rules are whole-word and case-insensitive, so both spellings in the test
line are replaced and `k8sctl` is not. If the same abbreviation appears with
different spacing (`k 8 s`), add a second plain rule; the find text's internal
whitespace is flexible, but it must be present.

#### Deleting a phrase

To remove boilerplate before it is spoken, leave the replacement empty:

| Field | Value |
|-------|-------|
| `find` | `As an AI language model,` |
| `regex` | off |
| `replace` | (empty) |
| `test` | `As an AI language model, I cannot browse.` |

The preview should show `I cannot browse.` An empty replacement is a deletion,
not an error. If the phrase leaves a double space or a stranded comma behind,
either include the punctuation in `find` or add a second rule that collapses
it; the preview shows the exact result.

### Previewing cleanup

The tab previews through the server, so the text shown is exactly what the TTS
model would receive for that clip. The preview accepts up to 5000 characters
and can be run with unsaved draft rules, which is how the rule editor's test
line works. It marks each changed stretch with its source (rule group, custom
rule, or dictionary) and reports a change count.

When the master switch is off, the preview still runs and says so; it does not
pretend the cleanup is active. The same preview is the quickest way to check a
group: paste a term the group should rewrite and compare the input and output.

## Dictionary

The Dictionary tab is one list used in both directions:

- **Read aloud** says an entry's `respelling` instead of its `term`.
- **Dictation** turns any of the entry's `also_hears` phrases back into
  `term`, and can hint the terms to the transcription model.

The list is `audio.voice_dictionary`, stored as JSON. At most 200 entries are
kept. An entry has:

| Field | Meaning |
|-------|---------|
| `term` | Required. The word or phrase to match in a reply (and the spelling dictation should produce). At most 100 characters. |
| `kind` | `respelling` (default) or `ipa`. |
| `respelling` | Plain words that sound right read aloud. Works on every model. At most 100 characters. May be empty for a dictation-only entry. |
| `ipa` | Required for `kind: ipa`, ignored otherwise. At most 100 characters. |
| `match_case` | Off: match whole-word, ignoring case. On: match only the exact case. |
| `also_hears` | Up to 10 transcript phrases that should become `term`. Each at most 100 characters. |

An entry with only `also_hears` is dictation-only: read-aloud skips it because
it has nothing to say.

### Respelling or IPA

A **respelling** is plain text chosen for how it sounds: `nginx` →
`engine ex`, `SQL` → `sequel`. It is model-agnostic and is what read-aloud
sends. This is the right choice for almost every entry.

**Phonetic (IPA)** stores a pronunciation in the International Phonetic
Alphabet for models that understand it. The current read-aloud path always
speaks the entry's `respelling`, even for an IPA entry — IPA is never sent to
the model — so give an IPA entry a respelling as well, or it will be skipped
by read-aloud. The IPA is kept with the entry for models and tooling that use
it. The dictation-only fields work the same for either kind.

### Match case

With **Match case** off (the default), a dictionary term matches any casing:
`nginx` also replaces `NGINX`. With it on, only the exact spelling matches.
That is how you distinguish a word from an acronym that looks the same:

| Term | Match case | Respelling | Result |
|------|------------|------------|--------|
| `us` | off | `U S` | Every "us" in a reply becomes "U S" — usually wrong. |
| `US` | on | `U S` | Only the uppercase country abbreviation is replaced. |

The two entries can coexist: they are different keys for duplicate detection.
Read-aloud tries the longest term first and applies the dictionary after the
built-in terms and the legacy pronunciations, so a dictionary entry wins over
both.

### Also hears

`also_hears` is the dictation side of an entry. List the phrases a transcript
might contain — the way people actually say it, or the way the model tends to
spell it — and dictation replaces them with `term`. Matching is whole-phrase,
case-insensitive, and any run of whitespace inside the phrase matches. The
longest phrase is tried first, punctuation around it is left in place, and a
replacement is never rescanned. If two entries claim the same phrase, the later
entry wins, matching the list's later-duplicate-wins rule.

Example: term `BAA`, also hears `Bay A`, `bay area`. A transcript saying "the
bay area badge" becomes "the BAA badge".

Correction applies to a complete transcript. The composer's live dictation
streams deltas and inserts them as they arrive, so it gets the vocabulary hint
but not the rewrite.

## Built-in terms

Turnstone ships five respellings that most voices mangle. They are shown in
the Dictionary tab, below the operator's entries:

| Term | Respelling |
|------|------------|
| `PostgreSQL` | `Postgres` |
| `systemctl` | `system control` |
| `kubectl` | `kube control` |
| `YAML` | `yammel` |
| `JSON` | `jay-son` |

Built-in terms apply after the rule groups and custom rules, and before the
dictionary entries. They are active only while
`audio.tts_normalize` is on.

Two ways to change one:

- **Override it.** Add a dictionary entry for the same term. The dictionary
  applies last, so the entry wins without switching the built-in off.
- **Switch it off.** Toggle it in the Dictionary tab; the term is stored in
  `audio.tts_builtin_terms_off` as a JSON list of term names, for example
  `["YAML"]`. Unknown names are ignored, and switching one off changes nothing
  else.

Switch a built-in off when its respelling is wrong for your team; add a
dictionary entry when you want a different pronunciation rather than none.

## Styles

A speaking style is a named natural-language instruction sent to the TTS model
for one read-aloud request. The Styles tab edits `audio.tts_styles`, a JSON
list of at most 20 styles. Each style has:

| Field | Meaning |
|-------|---------|
| `name` | Required, at most 40 characters, unique case-insensitively. |
| `instruction` | What to tell the model, at most 500 characters. Empty means plain delivery. |
| `in_menu` | Whether the style is offered in the per-reply style picker. |

Turnstone seeds three styles: **Professional** (calm and even), **Social**
(relaxed and warm) and **Plain** (an empty instruction, so the model's default
delivery). Edit, delete or reset them like any other list.

The [default speaking style](#default-speaking-style) is used when a request
names none. The style chosen beside the speaker button applies to that reading
only. An unknown name or a style with an empty instruction resolves to no
instruction; the request still plays.

### The Speaking styles capability

Instructions are only sent to a model whose definition declares
`supports_speech_instructions` — the **Speaking styles** capability in the
Models editor. This is an explicit opt-in, not inferred from the model name:
sending an unknown field to a backend is not harmless if it rejects the
request. On a model without the capability, styles are ignored and the picker
is hidden so it does not offer choices that cannot take effect.

Style names and instructions are model-independent. If two TTS models support
instructions, the same style list works for both; if one does not, it simply
reads without the instruction.

## Playback speed

`audio.tts_playback_rate` — default `1.0`, range 0.5–2.0 — changes how fast the
browser plays every read-aloud clip. Pitch is kept, so a faster reading does
not turn into a chipmunk. It changes playback only; the model still synthesizes
at its normal rate, so no audio is re-requested when the speed changes.

The player reads the value when it loads its read-aloud configuration, so a
saved change reaches replies played after a page reload. A failed read or a
value outside the range plays at 1.0.

Use it to even out a model that speaks noticeably slowly or quickly. It is not
a substitute for a pacing profile: the profile controls the silence between
clips, while playback speed changes the rate inside a clip. Tuning one does not
change the other.

## Voice persona

A voice session is a coordinator created with the `voice` persona. Use it when
the conversation is spoken rather than typed: you talk to it, its replies are
read aloud, and it is expected to answer briefly instead of producing a
document. Start it from the console dashboard's **Voice** tab: the tab forces
the persona, and the optional opening line you type becomes the session's
first message. The same create is available from the **Coordinator** tab with
**Voice** selected in the persona picker, or by passing `persona` on
`POST /v1/api/workstreams/new`:

```json
{"persona": "voice", "initial_message": "What needs my attention today?"}
```

The persona changes the session's instructions and which memory scopes it may
use, not the speech pipeline. Dictation, read-aloud, cleanup and pacing behave
exactly as described above.

### Spoken replies

The persona asks for replies that make sense out loud: lead with the answer,
keep the whole reply short, and prefer plain prose. A spoken reply has no
scrollback, and the player cannot read back the parts that carry meaning only
on screen — a fenced code block and a diagram become a short marker, images
and video are skipped, and each table row becomes its own clip. Ask for a code
sample or a table when you need one and the player will handle it; the persona
just does not volunteer one.

It also starts background agents only when you ask for work, not when you
think out loud. A voice session is easy to talk to in asides, and an aside
like "I wonder whether the tests pass" should not turn into a fan-out.

### Voice model role

`coordinator.voice_model_alias` · default empty (use the Coordinator model) · set in **Models → Roles**

The model alias coordinators created with the `voice` persona run on. It is a
role, not a per-session pick: the **Voice** row in Models → Roles sets the
default for every voice session. When empty, a voice session walks the ordinary
coordinator chain — `coordinator.model_alias`, then `model.default_alias`, then
the console's `[model].default`. A model chosen for one session in the launcher
still wins over the role.

Point it at a smaller or faster model when spoken turns should feel immediate;
leave it empty when voice and text coordinators share a model. Like the
Coordinator role, the alias is not checked against what is loaded: a stale or
misspelled value makes creating the voice session fail with
`model_not_loaded` instead of quietly launching on another model.

### Voice reasoning effort

`coordinator.voice_reasoning_effort` · default empty (use the Coordinator setting) · set in **Models → Roles**

Reasoning effort for voice-persona coordinators, using the same choices as the
Coordinator role. When empty, a voice session uses `coordinator.reasoning_effort`
and then the normal ladder: the model's own setting, `model.reasoning_effort`,
and the model's declared or serving-side default. A value set here applies only
to voice sessions; text coordinators keep their own setting.

Spoken turns are usually short and latency-sensitive, so a lower value than the
Coordinator role is often the right trade. Use `none` to disable reasoning
where the model supports that.

### Voice memories

A voice session does not have a memory scope of its own. It uses the same
scopes as an interactive session: `global`, its own `workstream`, `user`, and
the attached `project`. A voice conversation is for spitballing and setting
work up for an orchestrator, so the point is that what you say is visible where
the work continues. A `global` row is visible to every user and workstream on
the deployment, so any interactive or voice session reads the `global` rows a
voice session saved. A `user` row follows you into your other interactive and
voice sessions and no other user reads it. A text orchestrator is different: it
reads its own `coordinator` scope and the attached `project`, never `global` or
`user`, so it reads a voice memory only through a project both sessions are
attached to. An unscoped save follows the interactive rule too: it lands in the
attached `project` when there is one, otherwise in `global`.

A voice coordinator is still a coordinator by kind, but it can never read or
write the `coordinator` scope. That private namespace accumulates working
habits — "always research first", "read the whole file before editing", "run
the narrowed test file" — which are useful for text work and exhausting in a
spoken conversation. Keeping the gate on both kind and persona means a spoken
aside can neither see those rows nor plant one for the text coordinator to
read later.

Voice memories use the same body-free metadata index and
`memory(action='get', ...)` read path as every other scope; the initial index
lists exactly the rows an interactive session for the same user would see. See
[Structured Memory](memory.md#memory-scopes) for the mechanics. Rows written
under the retired `voice` scope during earlier releases were migrated into the
`global` scope. Those rows were private to the user who saved them and are now
visible to every user. Where a voice row shared its name with a `global` row or
with another user's voice row, only the newest was kept.

### Starting agents

Three settings bound the background work a voice session can start. All apply
only to coordinators created with the voice persona; text coordinators ignore
them.

| Setting | Default | Range | Effect |
|---------|---------|-------|--------|
| `coordinator.voice_max_agents_per_turn` | `1` | 0–10 | Child agents one spoken turn may start. A spawn call past the cap is refused with a note telling the model what the turn can still start. `0` stops voice sessions starting agents at all. |
| `coordinator.voice_max_requested_agents` | `4` | 0–10 | Ceiling on the budget a turn may take from a count you name; the budget is that count, never more than this and never less than `coordinator.voice_max_agents_per_turn`. |
| `coordinator.voice_child_model` | empty | any model alias; empty means the normal default | Model an agent starts on when the voice coordinator names none. |

The default cap is one because spoken asides are easy to mistake for
requests: an agent-minded coordinator that researches first will act on "I
wonder whether the tests pass". One agent per turn is enough for a real
request and small enough that a misheard aside does not fan out. Raise it when
you routinely ask the voice session for several agents at once ("start one
researcher and one engineer"); set it to `0` for a conversation-only session,
such as while driving.

`coordinator.voice_max_requested_agents` keeps the per-turn cap from
overruling a request you actually made. When a spawn call sets
`user_requested_count` and you named a count, the turn's budget becomes that
count — never more than this ceiling and never less than the normal cap — so
"chunk it up to four different agents" can start four in one turn instead of
needing three more. The guard does not take the model's word for it: the
latest genuine user message must itself name the count, as a digit or a
spoken number up to ten directly before "agent" or "agents" (one adjective,
as in "four different agents", is allowed). A number elsewhere in the
sentence, a standalone "each" and two different counts in one message all
fall back to the normal cap, so "one agent is enough" cannot be stretched into
a larger fan-out. Set this ceiling to `0` to refuse explicitly requested
wider turns; a normal cap of `0` is still a hard stop.

A refusal tells the model how many agents the turn can start, how many it has
started and how many can still start now, so the model starts what fits and
tells you what it left out. A batch is refused whole. When a batch is larger
than the turn allows, the refusal also says what a turn needs to hold it: the
number, said with the word agents ("four agents"). A bare "yes" or "four"
names no count, so the same batch is refused again after it. One more agent
needs no number, because your go-ahead opens a new turn.

`coordinator.voice_child_model` keeps a spoken spawn from waiting on a model
that is not loaded. It is empty by default, so an agent starts on the normal
default model, as it does for a text coordinator. Set it to a fast alias your
deployment keeps loaded when background work should not wait on the default
model, or to a stronger one when that work needs it. An alias the registry
does not know fails the spawn the same way it would for a text coordinator, so
name only an alias the deployment has.

Edit all three in Admin › Settings, section **Coordinator**. They are read
when a spawn is prepared, so a saved change applies to the next spawn without
reopening the session.

A voice brief carries any path or location you named verbatim, and tells the
agent to work from that path only: if it cannot be found, the agent reports
that and stops instead of reading a different directory as a substitute. This
matters when a path you say out loud exists on the host but not inside the
agent's container — the agent should say so, not fall back to an older
worktree. Set [`session.environment_notes`](settings.md#environment-notes) so
every agent is told where the host filesystem is mounted in your deployment.


## Agent reports

A text coordinator waits for its children: it calls `wait_for_workstream` and
its turn ends when they finish. A voice session cannot do that. The user has
usually finished speaking long before an agent does, and a turn that blocks
leaves the microphone silent with nothing to say. So a finished agent does not
interrupt anything. Its report is saved, and the next thing you say is where
it comes up.

When an agent you started stops — normally, or with an error — the session
stores its last message as a report. On your next spoken turn the model is
told, in one short internal note, which reports are waiting; it does not
receive their text. It answers you first, then offers them in one sentence,
for example "Your research came back — want the short version?". Only if you
say yes does it read the report aloud, and it can also drop a report you are
not interested in. Nothing is read aloud unasked, and nothing is lost if you
say nothing: a report waits until you ask for it or dismiss it.

Reports live in the database, not in the conversation, so they survive the
console restarting or the session being reopened. An agent that finished while
the console was down is offered the next time you speak.

Each agent gets one report per finished turn. An agent that runs again and
finishes again leaves a second report; state changes that do not finish a turn
produce nothing. A report whose agent never produced any text carries a short
placeholder rather than an empty body, and an agent that failed carries its
recorded error where there is one, so a failure is offered as readily as a
success.

`coordinator.voice_report_chime` (default off) controls the audible nudge for a
report that arrives while you are not speaking: a short chime and a badge
instead of the session starting to talk. The report is offered on your next
turn whether the setting is on or off, and the setting never makes the session
speak on its own. It applies only to voice sessions.

### Announcing finished agents

By default a finished agent waits for you to speak. Turn on
`audio.voice_announce_reports` (Voice page, Voice mode group; default off) and
an idle session speaks up instead: when an agent you started finishes and
nobody is talking to the session, it says in one sentence which agent
finished and asks whether you want to hear it — for example "The research
agent is done — want to hear it?". Answer yes and it reads the report; say no
and it can drop it.

The announcement plays even with the mic switched off, which is the point of
muting while you wait. With the mic on, it opens again after the
announcement so you can just answer. The session is only woken when it is
idle: an agent that finishes while you are mid-conversation is offered on
your next turn, as without the setting, and an agent you already heard about
on a spoken turn is not announced again. If an announcement starts while you
are in the middle of saying something, that half-finished clip is discarded,
just as it would be for a typed message.

Voice sessions no longer have `wait_for_workstream`. If the model asks for it
the call is refused, and the next turn's report offer is how the result
arrives. They have `voice_report` instead, which reads or drops a report. A
voice session keeps it when its persona allows only a fixed list of tools; only
a persona set to no tools goes without. Text coordinators are unchanged: they
keep the tool and the blocking wait.

## Auto-stop

Auto-stop ends a recording when you stop talking, so a spoken turn is one
click instead of two. While the microphone is recording, the page watches the
audio it is already capturing and stops the clip once you have been quiet
long enough. The clip is then transcribed exactly as if you had clicked the
button yourself — the dictionary hint, correction and every other dictation
behavior apply unchanged.

The detector runs inside the browser against the microphone stream dictation
already captured. Its model is served by the application itself — not a CDN —
and is loaded once per page, on the first recording made with auto-stop on.
Nothing is sent anywhere until the clip is uploaded for transcription, and no
extra permission prompt appears: it uses the same microphone grant as the
recording itself.

### Turning it on

`audio.stt_auto_stop` · default off · boolean

Off keeps today's behavior: the recording runs until you click the microphone
button again. On, the recording also ends itself once you have been quiet for
[`audio.stt_silence_ms`](#how-long-you-must-be-quiet). The button stays the
manual override in both directions — clicking it still stops a recording
immediately, and it is the only way to stop when the detector is unavailable.

Turn it on for hands-free spoken turns. Leave it off if you dictate long
answers with deliberate pauses (or think out loud between sentences) and would
rather decide when the clip ends.

### How long you must be quiet

`audio.stt_silence_ms` · default `900` · range 300–5000

How long the input must stay quiet before the recording ends. Raise it if
dictation cuts you off mid-thought or while you are looking something up;
lower it for snappier turns. A value below a few hundred milliseconds starts
cutting normal pauses between words.

### What counts as talking

`audio.stt_vad_threshold` · default `0.5` · range 0.1–0.9

For each audio frame the detector reports a speech probability between 0 and
1. A frame at or above this value is you talking; a frame below this value
minus 0.15 is silence. The gap between the two lines keeps a frame that
wobbles around the threshold during speech from starting the silence clock.

The recording can only stop after it has started. If you click the mic and say
nothing, it keeps recording until you click again, so a pause before your
first word never ends a turn early.

Audio between the two lines is neither speech nor silence. It cannot start a
recording, and because a stop needs an *unbroken* run of quiet it also
restarts the silence clock. That protects a pause from being cut short by one
noisy frame, at the cost of a room whose background noise sits in that band
never auto-stopping. Raise the threshold until the room's noise reads as
silence; lower it when quiet speech is missed.

### When the detector is unavailable

The detector ships with the application, so a normal deployment has it. If the
browser cannot load it — an older build without the files, or a browser that
refuses the module — dictation falls back to click-to-stop and
`audio.stt_auto_stop` has no effect. Nothing else about dictation changes.

Hands-free [voice mode](#voice-mode) with auto-stop on is the one place that
cannot fall back, because the mic button is its mic switch there and nothing
else ends a spoken turn. It turns itself off instead and says so on its status
line.

The mic reads these three settings when it first needs them on a page, so a
saved change reaches recordings started after a page reload.

## Frame capture (speaker gate groundwork)

Voice mode is being taught to tell speakers apart: a later release will check
each short stretch of speech against the enrolled user before it becomes a
turn. That needs raw audio in small pieces, and dictation captures one
compressed clip per turn — a codec stream only means something as a whole. This
section is the groundwork: while a recording runs, the page can tap the same
microphone through an AudioWorklet and send fixed 32 ms frames (16 kHz mono
PCM) to the server.

Transcription does not change. The compressed clip still goes to the
speech-to-text model exactly as before; the frames are a second, parallel tap
used only by the future speaker gate. The page cuts the frame stream into short
segments at the [segment gap](#segment-gap); the server buffers the frames in
memory per recording and stops accepting them at the [capture cap](#capture-caps).
The buffer is in memory only and expires a short while after the cap. Nothing is
written to disk, nothing is scored yet, and the feature is off by default.

### Turning frame capture on

`audio.stt_frame_capture` · default off · boolean

On, each dictation recording also streams raw frames to the server. Off keeps
today's behavior exactly: no worklet is created, no extra request is made, and
the only audio leaving the page is the clip you already sent for transcription.
Turn it on only to exercise the speaker-gate groundwork; the turn itself is
still assembled from the clip.

Frame capture is best-effort. A browser without AudioWorklet, a worklet that
fails to load, or a server that refuses a batch ends the frame tap and leaves
the recorder running — the dictation still uploads and transcribes. The
settings are read when the recording starts, so a saved change reaches the next
recording after a page reload.

### Segment gap

`audio.stt_segment_gap_ms` · default `250` · range 100–2000

How long a pause ends one segment. Segments are the unit a speaker verdict will
be attached to, so they have to be short enough that a new voice gets a fresh
check quickly, while a natural pause inside one person's sentence should not
split it. This is deliberately separate from
[`audio.stt_silence_ms`](#how-long-you-must-be-quiet): that clock stops the
recorder after 900 ms by default, and stopping a recording is not the same as
cutting it into segments.

Raise the gap when a speaker's ordinary pauses split their sentences into
several segments; lower it when two voices follow each other faster than the
gate can react.

### Capture caps

`audio.stt_frame_capture_max_seconds` · default `300` · range 10–3600

The hard limit on one recording's buffered frames, in seconds — about 32 KB per
second on the server, so 300 seconds is roughly 9.6 MB. At the cap the capture
closes and further batches are refused; the recording, the clip upload and the
transcript continue untouched. A capture also expires automatically a short
while after its cap, so a closed tab cannot pin memory.

The browser stops sending at the same cap. The server is the authority: it
rejects any batch that would cross the cap, even if an older page keeps
sending.

## Streaming read-aloud

By default a reply is read aloud only after it is finished: the speaker button
appears when the turn ends, and pressing it speaks the whole answer. With
streaming read-aloud on, the player starts as soon as the first **sentence** is
complete and keeps speaking while the rest of the reply is still being written.

The player receives the reply as it streams, so it can only act on text that
has arrived. It holds the trailing partial sentence back — a delta that stops
in the middle of a word, or on a full stop that might still become "3.14" or
"Dr." — and hands each completed sentence to the speech backend immediately.
At the end of the turn the remainder is flushed, so a reply that trails off is
still spoken in full. A cancel or a stop drops every clip that was queued but
not yet played; a new reply arriving in voice mode queues instead (see
[Queued replies](#queued-replies)).

Streaming and finished-reply playback share the same voice, style and playback
rate, and the same one-request-at-a-time rule: the next
sentence is synthesized while the current one plays. Only one reading plays at
a time on a page. Outside voice mode, starting a new streamed reply stops
anything still speaking; in voice mode the new reply waits its turn, and a
speaker-button press — not a later reply — is what stops the one playing. The
speaker button on finished replies is unchanged; it reads the whole reply again
from the beginning.

The two do not cut a reply the same way. Finished-reply playback reads the
rendered reply, so it knows a heading from a list item from a table cell.
Streaming reads the text as the model writes it: it cuts at every completed
sentence and every line break, and shapes each piece by itself. Of the pacing
profile it uses the clip sizes (`clip_min_chars` keeps a short lead-in such as
"Note:" with the rest of its line, `clip_max_chars` splits a long sentence) and
`max_clips`. The profile's pauses and structure fields do not apply to a
streamed reply: no pause is planned between its clips, every line is a clip of
its own, a short heading is not folded into the text after it, the text of a
code block is spoken instead of its marker, and a Markdown table is not
rebuilt, so its lines go to the cleanup as written, `|` marks included. What
[Order of operations](#order-of-operations) and
[Pacing profiles](#pacing-profiles) say about clips, pauses and structure
describes finished-reply playback.

`audio.tts_stream` · default off · on/off · Admin › Settings, section **Audio**

Off keeps the old behaviour: nothing is synthesized until you press the speaker
on a finished reply. Turn it on for a voice session whose replies should be
heard as they are written. The setting is deployment-wide and reaches the
browser with the rest of the read-aloud configuration, so a saved change
applies after a page reload. The browser may refuse to start audio that no
click preceded — a page that has had no interaction yet — in which case the
speaker on the finished reply still works.

### Queued replies

In a voice session, a reply that arrives while another is being read aloud
waits its turn instead of cutting in. Replies are spoken in arrival order, and
each keeps accumulating its text while it waits, so a burst of worker reports
is heard in full. Up to ten replies wait, far more than a real burst produces;
only an eleventh arrival drops the oldest waiting one. Stop, or pressing any
speaker button, clears the whole queue.

A speaker-button press is you taking over, so it still supersedes: the reply
being spoken stops, every waiting reply is dropped, and the chosen reply
speaks immediately. Leaving voice mode or closing the pane stops playback
through the same path. Text panes that read every message aloud keep the old
behaviour, where a new message stops the one playing.

## Voice mode

Voice mode turns the coordinator into a spoken conversation. You press the
**Voice** button once and then just talk: the microphone records, your turn is
sent when you stop, the reply is read aloud, and the microphone opens again for
the next thing you say. There is no second click per turn and nothing to press
to hear the answer.

It needs both a **Speech-to-text** and a **Text-to-speech** role
([Models → Roles](#speech-to-text-model-role)); without both, the button does
not appear. It is also meant to run with dictation's auto-stop on
([`audio.stt_auto_stop`](#turning-it-on)): the turn ends when you stop talking.
With auto-stop off the mode still works, but a turn ends only when you press
the mic button, so a spoken reply needs two clicks instead of none.

With auto-stop on, the mode depends on the
[silence detector](#when-the-detector-is-unavailable). If the detector cannot
watch a recording — it did not load, or it could not start on the microphone —
the mode turns itself off, throws that recording away, and the status line
reads **Voice mode stopped — this page cannot tell when you stop talking.
Reload to try again.** The detector is loaded once per page, so reloading is
what gives it another chance; dictation with the mic button works meanwhile.

### Turning the mic off without leaving voice mode

With auto-stop on, the mic button becomes the session's mic switch while voice
mode is on. Press it and the microphone closes: anything half-recorded is
thrown away, and the status line reads **Mic off — replies still play**.
Voice mode itself stays on, so a reply that is still coming — a worker
finishing a job, a report the coordinator reads out — plays as usual; the mic
just does not open afterwards. That is the switch for talking to someone in
the room while you wait, without the session taking it as your next turn.
Press the mic button again to start listening.

The switch works while the coordinator is thinking or speaking too: muting
then only stops the mic from reopening when the turn ends. It also works while
a clip is being transcribed: muting then throws that clip away, so it is not
sent when you unmute. Turning voice mode
off clears it, so the next session starts listening. With auto-stop off the
mic button keeps its dictation job (it is how a spoken turn ends), so there
is no mute switch.

### Idle microphone

`audio.voice_idle_mute_seconds` · default `60` · range 0–3600 seconds

A voice session left open is a live microphone. Talking to someone in the room
("yeah, go ahead and delete that") or to another model in another tab would be
heard and sent as an instruction. So after this many seconds with the mic open
and no speech heard, voice mode turns its own mic off. It is the same switch as
the mic button, and the status line reads **Mic off after a quiet stretch —
press the mic to listen**. Voice mode stays on, and anything still coming is
read aloud; once such a reply has played, the line is the mic switch's usual
**Mic off — replies still play**. Press the mic button to listen again.

Only open-mic time counts. Speech restarts the clock, and the time spent
waiting for a reply or playing one does not count, so a long job never mutes
the mic out from under the next turn. A clip still open when the mic turns off
is discarded, not sent: steady room noise can hold one open long after you
stop talking. `0` never turns the mic off. With auto-stop off there is no mute
switch, so this has no effect.

### Half-duplex

The microphone is closed while anything plays. While a reply is being read —
and while the coordinator is thinking — the mic is not recording, so the page
never hears its own voice and never transcribes it into your next turn.

The trade is that you cannot interrupt. Speaking over a reply does nothing: the
reply plays to its end (or you press Stop), and only then does the microphone
reopen. Barge-in — cutting the reply off by talking — is not part of this mode.
Use the Stop button to cut a reply short; the microphone reopens as soon as the
turn settles.

The same holds for audio you start yourself. Pressing the speaker on an
earlier reply while the mode is on closes the microphone for that read-aloud
and reopens it when the read-aloud ends, or when you press the speaker again
to stop it. Pressing a speaker while a reply is being read replaces that
reply, and the microphone stays closed until the new read-aloud is over. A
read-aloud already playing when you turn the mode on is waited for in the same
way: the microphone opens when it ends.

Audio from another session on the same page counts as well. Every session has
its own player, and starting one stops the others. A speaker pressed in a
second session closes this session's microphone until that read-aloud ends or
is stopped. While the microphone is waiting for it, the status line here reads
**Waiting for another session's audio…**, and the microphone button behaves as
it does while a reply is read aloud. A reply of this session's own that is
still being written or read is not affected: it is waited for as usual, and
starting to speak it stops the other read-aloud.

Dictating in another session on the page holds this one's microphone too. With
both open, the sentence you dictate there would be recorded here as well and
sent as a turn. A sentence you had already spoken here is still sent: starting
to dictate there ends it, even if the pause of `audio.stt_silence_ms` has not
run out. The reply to it is read aloud when it comes, also while you are still
dictating there. A recording in which nothing was said is dropped. Without
auto-stop the page cannot tell the two apart, so it drops a sentence as well,
unless you had already ended it with the microphone button. A sentence spoken
while the speech detector is still loading is dropped too. While the microphone
is waiting for the other one, the status line here reads **Waiting for another
session's microphone…**, and the microphone button behaves as it does while a
reply is read aloud. The microphone opens again as soon as the other recording
ends.

In every other case a clip that is still recording or being transcribed when
the microphone closes is abandoned, not queued. That covers a typed turn
starting, a speaker press, and turning the mode off. Its upload is stopped.
Words it had already put in the composer are taken out again as long as you
have not edited the composer since; once you have typed on after them they
stay, because they can no longer be told from yours. Replaying a stale clip
later would send a turn you have moved past. A dictation that was already being
transcribed when you turned the mode on is not part of this. Closing the
microphone does not drop it, and it does not start a turn: its words wait in
the composer for your next sentence. One that was still recording becomes the
mode's first clip. If something is being read aloud at that moment, or someone
is dictating in another session, it is dropped instead, and the microphone
opens when that is over.

A spoken turn sends everything in the composer, not only the words of the
clip. Text you typed before speaking goes out with the sentence, so you can
type a path or a name and say the rest. Clear the composer first when the
typed text is not meant for this turn.

### The button and the status line

**Voice** sits beside the microphone in the composer, labelled rather than
icon-only so the two controls cannot be confused: the microphone is push-to-
talk dictation, Voice is the hands-free loop. With the mode on, the button is
outlined in the accent color.

Below the composer, a short status line says what the loop is doing:

| Status | Meaning |
|--------|---------|
| **Listening…** | The microphone is open. Speak; the clip ends when you stop. |
| **Transcribing…** | The clip is uploading. The mic is closed. |
| **Thinking…** | Your turn was sent and the coordinator is working. The mic is closed. |
| **Speaking…** | The reply is being read aloud. The mic is closed. |

The line is the only place the state is visible, and it is the answer to "why
is the microphone not picking me up?" — it is closed on purpose until the turn
is over.

The mic button follows the same rule. With auto-stop off it is how a spoken
turn ends, so it is live while the mode listens. It is disabled while the
coordinator is thinking and while anything is read aloud, and comes back
together with the microphone, so a press cannot record the reply. With
auto-stop on it is the [mic switch](#turning-the-mic-off-without-leaving-voice-mode)
instead, and stays live the whole time the mode is on.

Pressing **Voice** again turns the mode off immediately. A recording in flight
is discarded rather than transcribed, playback stops, and nothing else fires.
Closing the pane does the same.

### The spectrum strip

While voice mode is on, a thin strip sits at the top of the right panel, above
**Children**. Its bars are the live frequency content of whoever is talking,
read from the audio itself rather than animated: orange bars are the
coordinator speaking, grey-blue bars are your microphone, and a flat grey line
means nobody is. The bars cover the speech range from 80 Hz to 8 kHz on a log
scale, so a low voice and a high one both move across the strip.

When you finish a spoken turn, the strip hands off: from the moment the heard
text is sent, while the coordinator is thinking, the bars cross-fade from your
grey-blue to the reply's orange over about half a second. The reply's first
audio starts with the bars already orange, so the colour does not jump when
the voice begins; a cancel or an error returns them to grey-blue instead.

The microphone is read through a branch that never reaches the speakers, so
nothing is echoed back and the browser does not ask for the microphone a second
time. A reply is read through its own audio element: the element is routed
through the page's audio graph, which reaches the speakers, so the strip reads
exactly what you hear. The tap is made once per element, not once per sentence,
so a segmented reply is read continuously across its clips. If the browser has
not let the page start audio yet, the element keeps its native playback path
until it has, so a reply is never muted to draw a strip.

The bar colour is read from the console's own tokens rather than hard-coded,
and a theme switch repaints the strip in the new theme. When the microphone
closes or the reply stops, the bars fall back to the resting line instead of
holding the last frame, and the strip stops animating once they have settled.
The strip only does work while something is speaking or settling and the tab
is visible, and it is removed when voice mode ends. With reduced motion
turned on in your system settings, the bars give way to a single level meter
that still falls when the audio stops.

### One session at a time

Voice mode is on in one coordinator session per browser page. A session keeps
running when you bring another one to the front, so a session left in the mode
goes on listening and replying while you read a worker's pane; that is what
hands-free is for. Two sessions listening at once would both record the same
sentence and both send it, so turning the mode on in a second session turns it
off in the first. The first session's status line then reads **Voice mode is
now on in another session**, until you turn the mode on there again.

Another browser tab or window is a page of its own and is not covered. The
browser's recording mark on a tab is the sign that its microphone is open.

### The setting

`audio.voice_mode_enabled` · default on · boolean

Whether coordinator sessions offer the Voice button. It is the single switch
for the mode: off hides the button in every pane opened after the change. A
pane reads the setting once, when it opens. One that is already open keeps
its button, and a mode that is on, until it is reopened, reconnected after its
session dropped, or the page is reloaded. A pane whose read of the setting
fails offers the button, as the default would. The other requirements — both
roles configured, and a browser that supports microphone capture — are checked
separately, so turning this on cannot make the button appear where it could
not work.

The button appears **on** only for a voice session you have just started
from the launcher's **Voice** tab, in the same page. Everything else opens
with the mode **off**: other personas, and a voice session the page did not
just start. That includes a reload, a browser restoring the tab after a
restart, and a Turnstone redeploy, so a session you forgot about never comes
back as a live microphone. Either way the button is the override: press it to
turn the mode on in any session, or off in a voice one.

### When to turn the setting off

The setting covers every coordinator session on the deployment. To stop the
loop in one session, press **Voice**.

Turn `audio.voice_mode_enabled` off for a conversation-only deployment, or
where the microphone must not open without a deliberate click. Dictation is
unaffected: the mic button still records a clip per click. The setting only
controls the hands-free loop.

Leave it on where a voice session is the point. A voice session you have
just started opens listening as soon as the page has confirmed both roles, so
the browser's microphone permission prompt appears at open rather than on a
click. A browser
that refuses the microphone leaves the mic button in its blocked state and
nothing is recorded; other personas start with the loop off and wait for the
button.

