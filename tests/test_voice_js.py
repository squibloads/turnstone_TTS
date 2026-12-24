"""voice.js: the Admin › Voice shell's settings model and save/reset calls.

The page is ordinary DOM layout, so the harness pins the parts that can be
wrong silently: which ``audio.*`` settings the Settings tab owns (the model
roles and the two JSON-list editors belong elsewhere), how a default style is
offered when the stored name no longer matches a style, and the request
bodies the settings API sees.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from tests._js_harness_helpers import extract_braced, node_skip, run_node_source

pytestmark = node_skip

_VOICE = Path(__file__).resolve().parents[1] / "turnstone" / "console" / "static" / "voice.js"
_ADMIN = Path(__file__).resolve().parents[1] / "turnstone" / "console" / "static" / "admin.js"

# A fixed fixture for the grouping logic, not the list the page ships: that one
# is pinned against the settings registry further down.
_GROUPS = """
const VOICE_SETTING_GROUPS = [
  {
    id: "dictation",
    label: "Dictation",
    keys: ["audio.stt_prompt", "audio.stt_dictionary_hint", "audio.stt_dictionary_correct"],
  },
  {
    id: "read-aloud",
    label: "Read aloud",
    keys: [
      "audio.tts_voice",
      "audio.tts_playback_rate",
      "audio.tts_style",
      "audio.tts_pronunciations",
    ],
  },
];
const VOICE_MAX_STYLES = 20;
"""

_ROLES = 'const MODEL_ROLES = [{aliasKey: "audio.stt_model_alias"}, {aliasKey: "audio.tts_model_alias"}];'


def _source(*signatures: str, prelude: str = "") -> str:
    body = _VOICE.read_text(encoding="utf-8")
    return prelude + "\n".join(extract_braced(body, sig) for sig in signatures)


def _run(source: str, body: str) -> None:
    result = run_node_source("import assert from 'node:assert/strict';\n" + source + "\n" + body)
    assert result.returncode == 0, result.stderr


def test_voice_js_parses() -> None:
    """The shell is a classic script loaded by index.html; a syntax error in
    the top-level IIFEs would take the whole tab down and the sliced unit
    tests would still pass."""
    proc = subprocess.run(
        ["node", "--check", str(_VOICE)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr


def test_the_voice_rows_use_the_shared_settings_component() -> None:
    """The default style is the shared select branch and pronunciations is the
    new multi-line branch — both inside .settings-row, so the Settings tab's
    dirty/save/reset wiring keeps working."""
    source = r"""
const ALIAS_SETTING_KEYS = [];
const INHERIT_EMPTY_LABEL_KEYS = [];
function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/\"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
""" + extract_braced(_ADMIN.read_text(encoding="utf-8"), "function _renderSettingRow(item) {")
    _run(
        source,
        r"""
const base = {
  key: "audio.tts_style", value: "Social", source: "storage", type: "str",
  default_value: "", description: "Default speaking style", section: "audio",
  is_secret: false, choices: ["", "Professional", "Social"], restart_required: false,
  help: "", reference_url: "",
};
const styleRow = _renderSettingRow(base);
assert.match(styleRow, /class="settings-row" data-row-key="audio\.tts_style"/);
assert.match(styleRow, /<select data-setting-key="audio\.tts_style"/);
assert.match(styleRow, /<option value="Social" selected>Social<\/option>/);
assert.match(styleRow, /data-save-key="audio\.tts_style"/);
assert.match(styleRow, /data-reset-key="audio\.tts_style"/);

const pronRow = _renderSettingRow({
  ...base,
  key: "audio.tts_pronunciations",
  value: "SQL = sequel\nnginx = engine x < fast & clear",
  choices: null,
  source: "default",
  multiline: true,
});
assert.match(pronRow, /<textarea data-setting-key="audio\.tts_pronunciations"[^>]*rows="6"/);
assert.match(pronRow, /SQL = sequel\nnginx = engine x &lt; fast &amp; clear<\/textarea>/);
assert.doesNotMatch(pronRow, /<input type="text" data-setting-key="audio\.tts_pronunciations"/);
assert.doesNotMatch(pronRow, /data-reset-key=/, "a default-sourced row offers no reset");
""",
    )


def test_style_names_are_tolerant_of_stored_junk() -> None:
    _run(
        _source("function _voiceStyleNames(raw) {", prelude=_GROUPS),
        """
assert.deepEqual(_voiceStyleNames(""), []);
assert.deepEqual(_voiceStyleNames("not json"), []);
assert.deepEqual(_voiceStyleNames('{"name": "Plain"}'), []);
assert.deepEqual(
  _voiceStyleNames(JSON.stringify([
    {name: "Professional", instruction: ""},
    null,
    {name: 7},
    {name: "  "},
    {instruction: "no name"},
    {name: " Social "},
  ])),
  ["Professional", "Social"],
  "only non-empty string names survive; names are trimmed",
);
// Names are unique case-insensitively and the later entry wins, matching
// parse_styles in turnstone/core/voice_config.py.
assert.deepEqual(
  _voiceStyleNames(JSON.stringify([{name: "Plain"}, {name: "plain"}])),
  ["plain"],
);
const capped = [];
for (let i = 0; i < 25; i++) capped.push({name: "style " + i});
assert.equal(_voiceStyleNames(JSON.stringify(capped)).length, 20);
""",
    )


def test_the_default_style_choice_keeps_an_unknown_stored_name() -> None:
    _run(
        _source(
            "function _voiceStyleChoices(raw, current) {",
            "function _voiceStyleNames(raw) {",
            prelude=_GROUPS,
        ),
        """
const styles = JSON.stringify([{name: "Professional"}, {name: "Plain"}]);
assert.deepEqual(_voiceStyleChoices(styles, ""), {
  choices: ["", "Professional", "Plain"],
  value: "",
});
// A stored name that differs only in case selects the canonical style.
assert.deepEqual(_voiceStyleChoices(styles, "professional"), {
  choices: ["", "Professional", "Plain"],
  value: "Professional",
});
// A name removed from the styles list is still offered, or the select would
// silently paint the first style while the stored value is something else.
assert.deepEqual(_voiceStyleChoices(styles, "Radio"), {
  choices: ["", "Professional", "Plain", "Radio"],
  value: "Radio",
});
// Bad JSON must not lose the stored default either.
assert.deepEqual(_voiceStyleChoices("broken", "Radio"), {
  choices: ["", "Radio"],
  value: "Radio",
});
""",
    )


def test_the_settings_tab_owns_the_non_editor_audio_settings() -> None:
    _run(
        _source(
            "function _voiceSettingsFrom(valuesArr, schemaArr) {",
            "function _voiceSettingGroups(items) {",
            "function _voiceStyleChoices(raw, current) {",
            "function _voiceStyleNames(raw) {",
            prelude=_GROUPS + _ROLES,
        ),
        """
const schema = (key, extra) => Object.assign(
  {key, type: "str", default: "", description: key + " description", section: "audio", help: key + " help"},
  extra,
);
const value = (key, val, source) => ({key, value: val, source: source || "default", type: "str"});
const styles = [{name: "Professional"}, {name: "Social"}, {name: "Plain"}];
const values = [
  value("audio.stt_model_alias", ""),
  value("audio.tts_model_alias", ""),
  value("audio.voice_dictionary", "[]"),
  value("audio.tts_styles", JSON.stringify(styles)),
  value("audio.tts_profiles", '{"tts-qwen":{"max_clips":50}}'),
  value("audio.tts_rewrite_rules", "[]"),
  value("audio.tts_cleanup_disabled", '["versions"]'),
  value("audio.tts_builtin_terms_off", '["YAML"]'),
  value("audio.stt_prompt", "domain words", "storage"),
  value("audio.stt_dictionary_hint", true),
  value("audio.stt_dictionary_correct", false),
  value("audio.tts_voice", "alloy"),
  value("audio.tts_playback_rate", 1.25, "storage"),
  value("audio.tts_normalize", true),
  value("audio.tts_style", "social"),
  value("audio.tts_pronunciations", "SQL = sequel"),
  value("model.default_alias", "chat"),
  value("audio.zz_future", "new"),
];
const items = _voiceSettingsFrom(values, [
  schema("audio.stt_prompt"),
  schema("audio.stt_dictionary_hint", {type: "bool", default: true}),
  schema("audio.stt_dictionary_correct", {type: "bool", default: true}),
  schema("audio.tts_voice"),
  schema("audio.tts_playback_rate", {type: "float", default: 1.0}),
  schema("audio.tts_normalize", {type: "bool", default: true}),
  schema("audio.tts_style"),
  schema("audio.tts_pronunciations"),
  schema("audio.zz_future"),
]);
assert.deepEqual(items.map((item) => item.key), [
  "audio.stt_prompt",
  "audio.stt_dictionary_hint",
  "audio.stt_dictionary_correct",
  "audio.tts_voice",
  "audio.tts_playback_rate",
  "audio.tts_style",
  "audio.tts_pronunciations",
  "audio.zz_future",
], "the deliberate group order, then a future setting alphabetically");
const byKey = Object.fromEntries(items.map((item) => [item.key, item]));
assert.equal(byKey["audio.voice_dictionary"], undefined, "the dictionary has its own tab");
assert.equal(byKey["audio.tts_styles"], undefined, "the styles editor has its own tab");
assert.equal(byKey["audio.stt_model_alias"], undefined, "role pickers live in Models -> Roles");
assert.equal(byKey["audio.tts_model_alias"], undefined);
assert.equal(byKey["audio.tts_profiles"], undefined, "the pacing profile editor owns it");
assert.equal(byKey["audio.tts_rewrite_rules"], undefined, "the Text cleanup tab owns it");
assert.equal(byKey["audio.tts_cleanup_disabled"], undefined, "the Text cleanup tab owns it");
assert.equal(byKey["audio.tts_builtin_terms_off"], undefined, "the Dictionary tab owns it");
assert.equal(byKey["audio.tts_normalize"], undefined, "the cleanup master switch moved tabs");
assert.equal(byKey["audio.stt_prompt"].source, "storage");
assert.equal(byKey["audio.stt_prompt"].description, "audio.stt_prompt description");
assert.equal(byKey["audio.stt_prompt"].help, "audio.stt_prompt help");
assert.equal(byKey["audio.tts_pronunciations"].multiline, true);
assert.deepEqual(byKey["audio.tts_style"].choices, ["", "Professional", "Social", "Plain"]);
assert.equal(byKey["audio.tts_style"].value, "Social", "case-insensitive match, canonical spelling");

const groups = _voiceSettingGroups(items);
assert.deepEqual(groups.map((group) => group.id), ["dictation", "read-aloud", "other"]);
assert.deepEqual(groups[0].items.map((item) => item.key), [
  "audio.stt_prompt",
  "audio.stt_dictionary_hint",
  "audio.stt_dictionary_correct",
]);
assert.deepEqual(groups[2].items.map((item) => item.key), ["audio.zz_future"]);
""",
    )


def _shipped_group_keys() -> list[str]:
    """The setting keys the shipped VOICE_SETTING_GROUPS names, in order."""
    body = _VOICE.read_text(encoding="utf-8")
    start = body.index("const VOICE_SETTING_GROUPS = [")
    return re.findall(r'"(audio\.[a-z0-9_]+)"', body[start : body.index("\n];", start)])


def test_the_shipped_groups_name_real_settings_once_each() -> None:
    """The grouping tests above run on a fixture, so they cannot say whether the
    list the page ships is sound.  Every key it names has to be a registered
    setting (a misspelt one drops its row into "Other" without an error), no key
    may sit in two groups, and the settings with an editor or picker of their own
    stay out."""
    from turnstone.core.settings_registry import SETTINGS

    keys = _shipped_group_keys()
    assert keys, "VOICE_SETTING_GROUPS was not found in voice.js"
    assert [key for key in keys if key not in SETTINGS] == []
    assert len(keys) == len(set(keys))
    elsewhere = {
        "audio.voice_dictionary",
        "audio.tts_styles",
        "audio.stt_model_alias",
        "audio.tts_model_alias",
    }
    assert not elsewhere & set(keys)


def test_saving_a_setting_puts_the_typed_value() -> None:
    _run(
        _source("function saveVoiceSetting(key, value) {"),
        """
const calls = [];
const authFetch = (url, init) => {
  calls.push([url, init]);
  return Promise.resolve({ok: true, json: () => Promise.resolve({})});
};
const toasts = [];
const showToast = (text) => toasts.push(text);
let reloads = 0;
const loadVoiceSettings = () => { reloads++; };
const drain = async () => { for (let i = 0; i < 3; i++) await new Promise(setImmediate); };

saveVoiceSetting("audio.tts_voice", "alloy");
await drain();
assert.equal(calls.length, 1);
assert.equal(calls[0][0], "/v1/api/admin/settings/audio.tts_voice");
assert.equal(calls[0][1].method, "PUT");
assert.deepEqual(calls[0][1].headers, {"Content-Type": "application/json"});
assert.deepEqual(JSON.parse(calls[0][1].body), {value: "alloy"});
assert.deepEqual(toasts, ["Setting saved"]);
assert.equal(reloads, 1);
""",
    )


def test_a_refused_setting_shows_the_servers_message() -> None:
    _run(
        _source("function saveVoiceSetting(key, value) {"),
        """
const calls = [];
const authFetch = (url, init) => {
  calls.push([url, init]);
  return Promise.resolve({ok: false, status: 400, json: () => Promise.resolve({error: "too long"})});
};
const toasts = [];
const showToast = (text) => toasts.push(text);
let reloads = 0;
const loadVoiceSettings = () => { reloads++; };
const drain = async () => { for (let i = 0; i < 3; i++) await new Promise(setImmediate); };

saveVoiceSetting("audio.tts_pronunciations", "SQL = sequel");
await drain();
assert.equal(calls.length, 1);
assert.deepEqual(toasts, ["Error: too long"]);
assert.equal(reloads, 0, "a refused save keeps the editor as it is");
""",
    )


def test_a_refused_toggle_goes_back_to_the_stored_value() -> None:
    """A toggle commits on the flip.  A refused save leaves the stored value as
    it was, so the box goes back with it; it used to stay flipped, showing a
    state the server did not have, until the next reload."""
    _run(
        _source("function _saveVoiceToggle(box) {", "function saveVoiceSetting(key, value) {"),
        """
let ok = false;
const authFetch = () =>
  Promise.resolve({ok, status: ok ? 200 : 400, json: () => Promise.resolve(ok ? {} : {error: "no"})});
const showToast = () => {};
const loadVoiceSettings = () => {};
const box = {checked: true, getAttribute: () => "audio.tts_normalize"};
await _saveVoiceToggle(box);
assert.equal(box.checked, false, "refused: back to what is stored");
ok = true;
box.checked = true;
await _saveVoiceToggle(box);
assert.equal(box.checked, true, "saved: stays flipped");
""",
    )


def test_a_toggle_whose_save_outcome_is_unknown_asks_the_server() -> None:
    """A server error, an answer that cannot be read and a dropped connection do
    not say the save was refused: the value may be stored (the route writes it
    before it publishes the change).  The box is not flipped back on a guess; it
    takes the value the server holds."""
    _run(
        _source(
            "function _saveVoiceToggle(box) {",
            "function _syncVoiceToggle(box, key) {",
            "function saveVoiceSetting(key, value) {",
        ),
        """
let put;
let stored;
const reads = [];
const authFetch = (url, init) => {
  if (init && init.method === "PUT") return put();
  reads.push(url);
  return Promise.resolve({ok: true, json: () => Promise.resolve({settings: [
    {key: "audio.tts_enabled", value: true},
    {key: "audio.tts_normalize", value: stored},
  ]})});
};
const toasts = [];
const showToast = (text) => toasts.push(text);
let reloads = 0;
const loadVoiceSettings = () => { reloads++; };
const box = {checked: true, getAttribute: () => "audio.tts_normalize"};

put = () => Promise.resolve({ok: false, status: 500, json: () => Promise.reject(new SyntaxError("not JSON"))});
stored = true;
await _saveVoiceToggle(box);
assert.equal(box.checked, true, "the write landed: the box keeps the new value");
assert.deepEqual(reads, ["/v1/api/admin/settings"], "the page asks the server what is stored");
assert.deepEqual(toasts, ["Error: HTTP 500"]);

put = () => Promise.resolve({ok: false, status: 502, json: () => Promise.resolve({error: "bad gateway"})});
stored = false;
await _saveVoiceToggle(box);
assert.equal(box.checked, false, "the write did not land: the box shows what is stored");
assert.equal(reads.length, 2, "a server error that names itself is still not a refusal");

box.checked = true;
put = () => Promise.reject(new Error("network down"));
await _saveVoiceToggle(box);
assert.equal(box.checked, false, "no answer to the save: the stored value again");
assert.equal(reads.length, 3);

box.checked = true;
put = () => Promise.resolve({ok: false, status: 400, json: () => Promise.resolve({error: "no"})});
await _saveVoiceToggle(box);
assert.equal(box.checked, false, "a refusal still goes back");
assert.equal(reads.length, 3, "and needs no read");
assert.equal(reloads, 0, "the tab is never redrawn, so text typed in another editor is kept");
""",
    )


def test_an_unknown_toggle_outcome_leaves_the_tab_alone_when_the_server_cannot_be_asked() -> None:
    """The commonest unknown outcome is a dropped connection, and then the read
    fails as well.  Reloading the tab at that point replaced every editor on it
    with a load error.  Nothing is known, so the box stays as the user left it,
    and so does the rest of the tab."""
    _run(
        _source(
            "function _saveVoiceToggle(box) {",
            "function _syncVoiceToggle(box, key) {",
            "function saveVoiceSetting(key, value) {",
        ),
        """
let read;
const authFetch = (url, init) =>
  init && init.method === "PUT" ? Promise.reject(new Error("network down")) : read();
const toasts = [];
const showToast = (text) => toasts.push(text);
let reloads = 0;
const loadVoiceSettings = () => { reloads++; };
const box = {checked: true, getAttribute: () => "audio.tts_normalize"};
const answers = [
  () => Promise.reject(new Error("network down")),
  () => Promise.resolve({ok: false, status: 503, json: () => Promise.resolve({error: "busy"})}),
  () => Promise.resolve({ok: true, json: () => Promise.reject(new SyntaxError("not JSON"))}),
  () => Promise.resolve({ok: true, json: () => Promise.resolve({})}),
  () => Promise.resolve({ok: true, json: () => Promise.resolve({settings: [{key: "audio.tts_enabled", value: false}]})}),
  () => Promise.resolve({ok: true, json: () => Promise.resolve({settings: [{key: "audio.tts_normalize", value: "false"}]})}),
  () => Promise.resolve({ok: true, json: () => Promise.resolve({settings: [{key: "audio.tts_normalize", value: null}]})}),
];
for (const answer of answers) {
  read = answer;
  await _saveVoiceToggle(box);
  assert.equal(box.checked, true, "no stored value was read, so the box is not moved");
}
assert.equal(reloads, 0, "the tab is not reloaded into an error");
assert.equal(toasts.length, answers.length, "only the failed save is announced");
assert.ok(toasts.every((t) => t === "Error: network down"));
""",
    )


def test_a_toggle_is_off_until_its_save_is_settled() -> None:
    """Two flips in a row put two saves in flight, and nothing orders them: the
    older one could be stored last.  So the box takes no second flip before the
    first is settled.  After a confirmed save it stays off, because the reload
    draws a new one and would paint over a flip made on this one."""
    _run(
        _source(
            "function _saveVoiceToggle(box) {",
            "function _syncVoiceToggle(box, key) {",
            "function saveVoiceSetting(key, value) {",
        ),
        """
let put, read;
const authFetch = (url, init) => new Promise((resolve, reject) => {
  if (init && init.method === "PUT") put = {resolve, reject};
  else read = {resolve, reject};
});
const showToast = () => {};
let reloads = 0;
const loadVoiceSettings = () => { reloads++; };
const drain = async () => { for (let i = 0; i < 3; i++) await new Promise(setImmediate); };
const box = {checked: true, disabled: false, getAttribute: () => "audio.tts_normalize"};
const answer = (status, body) => ({ok: status < 400, status, json: () => Promise.resolve(body)});

_saveVoiceToggle(box);
assert.equal(box.disabled, true, "off while the save is out");
put.resolve(answer(400, {error: "no"}));
await drain();
assert.deepEqual([box.checked, box.disabled], [false, false], "refused: back, and usable again");

box.checked = true;
_saveVoiceToggle(box);
put.reject(new Error("network down"));
await drain();
assert.equal(box.disabled, true, "unknown outcome: still off while the server is asked");
read.resolve(answer(200, {settings: [{key: "audio.tts_normalize", value: false}]}));
await drain();
assert.deepEqual([box.checked, box.disabled], [false, false], "settled by what is stored");

box.checked = true;
_saveVoiceToggle(box);
put.reject(new Error("network down"));
await drain();
read.reject(new Error("network down"));
await drain();
assert.deepEqual([box.checked, box.disabled], [true, false], "nothing known: left as it is, usable");

_saveVoiceToggle(box);
put.resolve(answer(200, {}));
await drain();
assert.equal(reloads, 1);
assert.equal(box.disabled, true, "stored: the reload brings the next box");
""",
    )


def test_an_older_read_cannot_overrule_a_newer_flip() -> None:
    """Two saves in a row with an unknown outcome started two reads, and the
    first could answer last.  It put the older value into the box while the
    server held the newer one, until the settings were loaded again."""
    _run(
        _source(
            "function _saveVoiceToggle(box) {",
            "function _syncVoiceToggle(box, key) {",
            "function saveVoiceSetting(key, value) {",
        ),
        """
let stored = false;
const reads = [];
const authFetch = (url, init) => {
  if (init && init.method === "PUT") {
    stored = JSON.parse(init.body).value; // stored, but the answer is lost
    return Promise.reject(new Error("network down"));
  }
  const value = stored; // read now, answered when the test says so
  return new Promise((resolve) => reads.push(() => resolve({
    ok: true,
    json: () => Promise.resolve({settings: [{key: "audio.tts_stream", value}]}),
  })));
};
const showToast = () => {};
const loadVoiceSettings = () => {};
const drain = async () => { for (let i = 0; i < 3; i++) await new Promise(setImmediate); };
const box = {checked: false, disabled: false, getAttribute: () => "audio.tts_stream"};
// A browser ignores a click on a disabled box.
const flip = () => { if (!box.disabled) { box.checked = !box.checked; _saveVoiceToggle(box); } };

flip();
await drain();
flip(); // the first read is still out
await drain();
while (reads.length) { reads.pop()(); await drain(); } // the newest read answers first
assert.equal(box.checked, stored, "the box shows what the server holds");
flip();
await drain();
while (reads.length) { reads.pop()(); await drain(); }
assert.deepEqual([box.checked, stored], [false, false], "and the next flip goes through");
""",
    )


def test_an_unknown_save_outcome_keeps_a_typed_value() -> None:
    """No save reloads the tab on an unknown outcome.  A text editor keeps what
    was typed: loading the stored value over it would drop the edit whenever the
    save had not landed."""
    _run(
        _source("function saveVoiceSetting(key, value) {"),
        """
const authFetch = () =>
  Promise.resolve({ok: false, status: 500, json: () => Promise.reject(new SyntaxError("not JSON"))});
const toasts = [];
const showToast = (text) => toasts.push(text);
let reloads = 0;
const loadVoiceSettings = () => { reloads++; };

const saved = await saveVoiceSetting("audio.tts_pronunciations", "SQL = sequel");
assert.equal(saved, null, "neither stored nor refused");
assert.deepEqual(toasts, ["Error: HTTP 500"]);
assert.equal(reloads, 0);
""",
    )


def test_resetting_a_setting_asks_first_then_deletes_it() -> None:
    _run(
        _source("function resetVoiceSetting(key) {"),
        """
let confirmed = null;
const showConfirmModal = (title, message, action, onConfirm) => {
  confirmed = {title, message, action, onConfirm};
};
const calls = [];
const authFetch = (url, init) => {
  calls.push([url, init]);
  return Promise.resolve({ok: true, json: () => Promise.resolve({})});
};
const toasts = [];
const showToast = (text) => toasts.push(text);
let reloads = 0;
const loadVoiceSettings = () => { reloads++; };
const drain = async () => { for (let i = 0; i < 3; i++) await new Promise(setImmediate); };

resetVoiceSetting("audio.tts_style");
assert.equal(calls.length, 0, "nothing is removed before the confirm");
assert.equal(confirmed.title, "Reset Setting");
assert.equal(confirmed.action, "Reset");
assert.match(confirmed.message, /audio\\.tts_style/);
confirmed.onConfirm();
await drain();
assert.deepEqual(calls, [["/v1/api/admin/settings/audio.tts_style", {method: "DELETE"}]]);
assert.deepEqual(toasts, ["Reset to default"]);
assert.equal(reloads, 1);
""",
    )
