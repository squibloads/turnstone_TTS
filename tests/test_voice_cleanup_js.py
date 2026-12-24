"""Admin › Voice › Text cleanup: the pure helpers behind the tab.

``turnstone/console/static/voice_cleanup.js`` is a classic script.  The DOM
mount, preview debounce and shelf wiring are browser-verified; everything the
tab derives from data — rule parsing, the disabled-group list, position
options, match labels, the AI prompt and the span renderer — is a pure
function exposed under ``window.TurnstoneVoiceCleanup`` and pinned here.

The index.html contract (tab order, host ids, script/css tags) is asserted in
this file too: the Voice shell finds a section by ``<section>-section`` and
``<section>-container``, so a renamed host silently blanks the tab.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests._js_harness_helpers import extract_braced, node_skip, run_node_source

pytestmark = node_skip

_ROOT = Path(__file__).resolve().parents[1]
_JS = _ROOT / "turnstone/console/static/voice_cleanup.js"
_INDEX = _ROOT / "turnstone/console/static/index.html"
_CSS = _ROOT / "turnstone/console/static/voice_cleanup.css"

_HARNESS = """
import assert from 'node:assert/strict';
globalThis.window = globalThis;
globalThis.document = {createElement: function () { return {}; }};
globalThis.TS_VOICE = {
  registerSection: function (section, loader) {
    globalThis.__registered = {section: section, loader: loader};
  },
};
// The real escapeHtml (utils.js) round-trips through a DOM node; the node
// harness has none, so use the same five replacements it performs.
function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
%(src)s
const VC = globalThis.TurnstoneVoiceCleanup;
%(body)s
"""


def _run(body: str) -> None:
    # Plain replacement, not % formatting: the JS under test is free to
    # contain a literal percent sign.
    source = _HARNESS.replace("%(src)s", _JS.read_text(encoding="utf-8")).replace("%(body)s", body)
    result = run_node_source(source)
    assert result.returncode == 0, result.stderr


# -- module surface and the shell contract ----------------------------------


def test_module_exposes_the_entry_point_and_pure_helpers() -> None:
    _run(
        """
assert.equal(typeof window.loadVoiceCleanup, "function");
assert.deepEqual(__registered.section, "voice-cleanup");
assert.equal(__registered.loader, window.loadVoiceCleanup);
for (const name of [
  "parseRules",
  "serializeRules",
  "parseDisabled",
  "toggleDisabled",
  "matchCountLabel",
  "changesLabel",
  "highlightSegments",
  "positionOptions",
  "applyRuleAt",
  "buildAiPrompt",
  "previewBody",
  "draftPreviewBody",
  "validateRuleDraft",
  "settingRowHtml",
  "groupsTableHtml",
  "rulesTableHtml",
  "ruleTypeLabel",
  "exampleText",
]) {
  assert.equal(typeof VC[name], "function", name + " must be exposed for the harness");
}
assert.equal(VC.VOICE_DOCS_URL, "https://github.com/turnstonelabs/turnstone/blob/main/docs/voice.md");
assert.deepEqual(VC.DEFAULT_LIMITS, {
  max_rules: 100,
  max_find_chars: 500,
  max_replace_chars: 500,
  max_test_chars: 500,
});
"""
    )


def test_contract_strings_and_shelf_copy_are_present() -> None:
    body = _JS.read_text(encoding="utf-8")
    for needle in [
        "audio.tts_normalize",
        "audio.tts_rewrite_rules",
        "audio.tts_cleanup_disabled",
        "/v1/api/admin/voice/meta",
        "/v1/api/admin/voice/preview",
        "/v1/api/admin/settings/schema",
        '"admin.settings"',
        "RWR-NEW",
        "RWR-EDIT",
        "voice-cleanup-find",
        "voice-cleanup-field-error",
        "Type the word or phrase exactly as it appears. Matches whole words and ignores case:",
        "Find is now a regular expression (Python flavor), case-sensitive; start with (?i) to ignore case.",
        "Don't write regex?",
        "after rule groups, before the dictionary",
        "Dictionary entries still win",
        "https://regex101.com/?flavor=python",
        "#text-cleanup",
        "#rule-groups",
        "#custom-rewrite-rules",
        "Runs in order, left to right like the tabs",
        "What the TTS model receives",
        "Built in; turn off any your model already reads well",
        "Custom rewrite rules",
        "for anything the groups don't cover",
        "text = the words you typed, matched whole-word and ignoring case",
        "Read-aloud only: dictation uses the dictionary",
    ]:
        assert needle in body, f"voice_cleanup.js lost {needle!r}"


def test_the_voice_shell_declares_the_text_cleanup_tab() -> None:
    html = _INDEX.read_text(encoding="utf-8")
    settings_btn = html.index('id="voice-tab-settings"')
    cleanup_btn = html.index('id="voice-tab-cleanup"')
    dictionary_btn = html.index('id="voice-tab-dictionary"')
    assert settings_btn < cleanup_btn < dictionary_btn, (
        "Text cleanup sits between Settings and Dictionary"
    )
    assert 'data-section="voice-cleanup"' in html
    assert 'aria-controls="voice-cleanup-section"' in html
    assert "Text cleanup" in html[cleanup_btn : cleanup_btn + 400]

    # _loadVoiceSection resolves both hosts as "<section>-section" and
    # "<section>-container"; anything else silently blanks the tab.
    assert 'id="voice-cleanup-section"' in html
    assert 'class="voice-section"' in html
    assert 'id="voice-cleanup-container"' in html
    assert 'id="voice-cleanup-section"' in html and html.index(
        'id="voice-cleanup-section"'
    ) < html.index('id="voice-dictionary-section"')

    assert '<link rel="stylesheet" href="/static/voice_cleanup.css" />' in html
    assert '<script src="/static/voice_cleanup.js"></script>' in html


def test_voice_cleanup_js_parses() -> None:
    """A syntax error in the IIFE would blank the tab; the sliced unit tests
    would still pass."""
    proc = subprocess.run(
        ["node", "--check", str(_JS)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr


def test_the_groups_table_gives_up_its_width_floor_on_a_narrow_screen() -> None:
    """The groups table sits inside the rules wrapper, whose two-class rule
    gives it a 660px floor.  The narrow-screen block has to lift the floor with
    a selector at least as specific, or the three-column table still scrolls
    sideways at phone width."""
    css = _CSS.read_text(encoding="utf-8")
    floor = ".voice-cleanup-rules-wrap .voice-cleanup-groups-grid {"
    assert "min-width: 660px;" in extract_braced(css, floor)
    narrow = extract_braced(css, "@media (max-width: 700px) {")
    assert floor in narrow, "the narrow block never out-ranks the 660px floor"
    assert "min-width: 0;" in extract_braced(narrow, floor)


# -- stored rules -----------------------------------------------------------


def test_parse_rules_is_tolerant_and_canonicalises_fields() -> None:
    _run(
        """
const L = VC.DEFAULT_LIMITS;
for (const raw of ["", "   ", "not json", "{}", "42", "null", '"x"']) {
  assert.deepEqual(VC.parseRules(raw, L), [], JSON.stringify(raw));
}
assert.deepEqual(VC.parseRules(undefined, L), []);

const items = [
  "nope",
  {find: ""},
  {find: "x".repeat(501)},
  {find: "ok", regex: "yes"},
  {find: "ok", replace: 7},
  {find: "ok", replace: "y".repeat(501)},
  {find: "ok", test: "z".repeat(501)},
  {find: "ok", enabled: "no"},
  {find: " k8s ", replace: "kubernetes"},
  {find: "a", replace: null, test: " a ", enabled: false},
];
assert.deepEqual(VC.parseRules(JSON.stringify(items), L), [
  {find: "k8s", regex: false, replace: "kubernetes", test: "", enabled: true},
  {find: "a", regex: false, replace: "", test: "a", enabled: false},
]);

const many = Array.from({length: 150}, (_, i) => ({find: "f" + i}));
assert.equal(VC.parseRules(JSON.stringify(many), L).length, 100);
assert.equal(
  VC.parseRules(JSON.stringify(many), {max_rules: 2, max_find_chars: 500, max_replace_chars: 500, max_test_chars: 500}).length,
  2,
);
"""
    )


def test_serialize_rules_uses_the_contract_field_order() -> None:
    _run(
        """
assert.equal(
  VC.serializeRules([{
    find: "k8s",
    regex: false,
    replace: "kubernetes",
    test: "to k8s",
    enabled: true,
  }]),
  '[{"find":"k8s","regex":false,"replace":"kubernetes","test":"to k8s","enabled":true}]',
);
assert.equal(VC.serializeRules([]), "[]");
assert.equal(
  VC.serializeRules([{find: "x", regex: true}]),
  '[{"find":"x","regex":true,"replace":"","test":"","enabled":true}]',
);
"""
    )


def test_validate_rule_draft_matches_the_server_caps() -> None:
    _run(
        """
const L = VC.DEFAULT_LIMITS;
assert.equal(VC.validateRuleDraft({find: "k8s", replace: "", test: ""}, L), "");
assert.match(VC.validateRuleDraft({find: "  "}, L), /Find is required/);
assert.match(VC.validateRuleDraft({find: "x".repeat(501)}, L), /500/);
assert.match(VC.validateRuleDraft({find: "x", replace: "y".repeat(501)}, L), /500/);
assert.match(VC.validateRuleDraft({find: "x", test: "z".repeat(501)}, L), /500/);
assert.match(
  VC.validateRuleDraft({find: "x".repeat(13)}, {max_rules: 100, max_find_chars: 12, max_replace_chars: 500, max_test_chars: 500}),
  /12/,
);
"""
    )


# -- disabled groups --------------------------------------------------------


def test_parse_disabled_keeps_known_ids_only_and_dedupes() -> None:
    _run(
        """
assert.deepEqual(
  VC.parseDisabled('["units", "versions", "units", "colours"]', ["units", "versions", "identifiers"]),
  ["units", "versions"],
);
assert.deepEqual(VC.parseDisabled('["units", 3, null]'), ["units"]);
for (const raw of ["", "not json", "{}", "42", "null"]) {
  assert.deepEqual(VC.parseDisabled(raw, ["units"]), []);
}
assert.deepEqual(VC.parseDisabled(undefined), []);
"""
    )


def test_toggle_disabled_adds_and_removes_without_mutating() -> None:
    _run(
        """
const base = ["units", "versions"];
assert.deepEqual(VC.toggleDisabled(base, "versions", true), ["units"]);
assert.deepEqual(VC.toggleDisabled(base, "dates", false), ["units", "versions", "dates"]);
assert.deepEqual(VC.toggleDisabled(base, "dates", true), base);
assert.deepEqual(VC.toggleDisabled(undefined, "units", false), ["units"]);
assert.deepEqual(VC.toggleDisabled(base, "units", false), base, "already off is unchanged");
assert.deepEqual(base, ["units", "versions"], "the input list is not mutated");
"""
    )


# -- preview labels and highlighting ---------------------------------------


def test_match_and_change_labels() -> None:
    _run(
        """
assert.equal(VC.matchCountLabel(0, false), "No match in the test line");
assert.equal(VC.matchCountLabel(0, true), "No match in the test line");
assert.equal(VC.matchCountLabel(1, false), "1 match");
assert.equal(VC.matchCountLabel(2, false), "2 matches");
assert.equal(VC.matchCountLabel(2, true), "2 matches \\u00b7 removed");
assert.equal(VC.changesLabel(0), "0 changes");
assert.equal(VC.changesLabel(1), "1 change");
assert.equal(VC.changesLabel(3), "3 changes");
"""
    )


def test_highlight_segments_escapes_every_piece_of_the_reply() -> None:
    _run(
        """
const text = "a <b> & c";
const html = VC.highlightSegments(
  text,
  [{start: 2, end: 5, source: "custom", label: "custom 1"}],
  function (span) { return span.label; },
);
assert.ok(html.startsWith("a "));
assert.ok(html.includes("&lt;b&gt;"));
assert.ok(!html.includes("<b>"), "reply markup is never injected");
assert.ok(html.includes("&amp;"));
assert.ok(html.includes('class="voice-cleanup-hl voice-cleanup-hl--custom"'));
assert.ok(html.includes('title="custom 1"'));

const grouped = VC.highlightSegments(
  "120ms and YAML",
  [
    {start: 0, end: 5, source: "group", label: "units"},
    {start: 10, end: 14, source: "dictionary", label: "dictionary"},
  ],
  function (span) { return span.source === "group" ? "units (built in)" : span.label; },
);
assert.ok(grouped.includes("voice-cleanup-hl--group"));
assert.ok(grouped.includes('title="units (built in)"'));
assert.ok(grouped.includes("voice-cleanup-hl--dictionary"));

// Out-of-range and overlapping spans are clipped/skipped, never allowed to
// duplicate or reorder the text.
const messy = VC.highlightSegments("abcdef", [
  {start: -2, end: 3, source: "group", label: "a"},
  {start: 2, end: 4, source: "custom", label: "b"},
  {start: 20, end: 30, source: "group", label: "c"},
]);
assert.ok(messy.includes(">abc</mark>"));
assert.ok(messy.includes("def"));
assert.equal((messy.match(/<mark/g) || []).length, 1);
assert.equal(VC.highlightSegments("plain", []), "plain");
"""
    )


# -- placement --------------------------------------------------------------


def test_position_options_describe_first_between_and_last() -> None:
    _run(
        """
const rules = [{find: "k8s"}, {find: "PR"}];
assert.deepEqual(VC.positionOptions(rules, null), [
  {value: 0, label: "First, before rule 1"},
  {value: 1, label: "After 1 \\u00b7 k8s"},
  {value: 2, label: "After 2 \\u00b7 PR (last)"},
]);
assert.deepEqual(VC.positionOptions([], null), [{value: 0, label: "First"}]);

// Editing excludes the rule itself: its own position is not "after itself".
assert.deepEqual(VC.positionOptions(rules, 0), [
  {value: 0, label: "First, before rule 1"},
  {value: 1, label: "After 1 \\u00b7 PR (last)"},
]);
assert.deepEqual(VC.positionOptions(rules, 1), [
  {value: 0, label: "First, before rule 1"},
  {value: 1, label: "After 1 \\u00b7 k8s (last)"},
]);
"""
    )


def test_apply_rule_at_inserts_and_moves() -> None:
    _run(
        """
const rules = [{find: "a"}, {find: "b"}, {find: "c"}];
const rule = {find: "x"};
const finds = (list) => list.map((item) => item.find);
assert.deepEqual(finds(VC.applyRuleAt(rules, null, 1, rule)), ["a", "x", "b", "c"]);
assert.deepEqual(finds(VC.applyRuleAt(rules, null, 3, rule)), ["a", "b", "c", "x"]);
assert.deepEqual(finds(VC.applyRuleAt(rules, null, 99, rule)), ["a", "b", "c", "x"]);
assert.deepEqual(finds(VC.applyRuleAt(rules, 0, 2, rule)), ["b", "c", "x"]);
assert.deepEqual(finds(VC.applyRuleAt(rules, 2, 0, rule)), ["x", "a", "b"]);
assert.deepEqual(finds(VC.applyRuleAt(rules, 1, 1, rule)), ["a", "x", "c"]);
assert.deepEqual(finds(rules), ["a", "b", "c"], "the input list is not mutated");
"""
    )


# -- AI prompt --------------------------------------------------------------


def test_find_rule_follows_a_rule_that_moved_and_admits_when_it_is_gone() -> None:
    """Rules have no name of their own: two may even be the same, so a rule is found by
    all it says, and copies are told apart only by the place it had."""
    _run(
        """
const rule = (find, more) => ({find, regex: false, replace: "", test: "", enabled: true, ...more});
const [a, b, c] = ["a", "b", "c"].map((find) => rule(find));
assert.equal(VC.findRule([a, b, c], b, 1), 1);
assert.equal(VC.findRule([b, c], b, 1), 0, "moved up");
assert.equal(VC.findRule([c, a, b], b, 1), 2, "moved down");
assert.equal(VC.findRule([a, c], b, 1), -1, "gone");
assert.equal(VC.findRule([], b, 1), -1);
for (const change of [{replace: "x"}, {regex: true}, {test: "x"}, {enabled: false}]) {
  assert.equal(VC.findRule([a, rule("b", change), c], b, 1), -1, "changed: " + JSON.stringify(change));
}
assert.equal(VC.findRule([a, b, a], a, 2), 2, "a copy is still in its place");
assert.equal(VC.findRule([c, a, b, a], a, 2), -1, "one of two copies, and no telling which");
"""
    )


def test_build_ai_prompt_includes_the_engine_contract_and_draft() -> None:
    _run(
        """
const prompt = VC.buildAiPrompt({
  find: "DT-(\\\\d+)",
  regex: true,
  replace: "D T \\\\1",
  test: "Ticket DT-1412 is open",
});
for (const needle of [
  "Write one custom rewrite rule for Turnstone read-aloud",
  "Engine: Python `re`, applied with re.sub.",
  "Case-sensitive. Start the pattern with (?i) to ignore case.",
  "It sees the reply as displayed, not the markdown source",
  "It runs on one clip at a time",
  "Dictionary respellings run after all rules and override them.",
  "The replacement is what the voice should SAY",
  "must not be able to match empty text, and is at most 500 characters.",
  "What I want: <describe it, e.g. \\"read ticket ids like DT-1412 as D T 1412\\">",
  "Example line: Ticket DT-1412 is open",
  "It should be read as: <how it should sound>",
  "My attempt so far: DT-(\\\\d+)  ->  D T \\\\1",
  "Reply with the pattern and the replacement on separate lines",
]) {
  assert.ok(prompt.includes(needle), "prompt lost: " + needle);
}
assert.ok(!prompt.endsWith("\\n"));
"""
    )


def test_build_ai_prompt_handles_empty_fields_and_the_delete_case() -> None:
    _run(
        """
const empty = VC.buildAiPrompt({find: "", regex: false, replace: "", test: ""});
assert.ok(empty.includes("Example line: <paste a line from a reply>"));
assert.ok(!empty.includes("My attempt so far"));

const deleting = VC.buildAiPrompt({find: "x", replace: "", test: "a x b"});
assert.ok(deleting.includes('My attempt so far: x  ->  (delete)'));

const custom = VC.buildAiPrompt(
  {find: "x", replace: "y", test: "a x"},
  {max_rules: 100, max_find_chars: 120, max_replace_chars: 500, max_test_chars: 500},
);
assert.ok(custom.includes("at most 120 characters"));
"""
    )


# -- preview request bodies -------------------------------------------------


def test_preview_bodies_follow_the_http_contract() -> None:
    _run(
        """
assert.deepEqual(VC.previewBody("hello"), {text: "hello"});
assert.deepEqual(VC.previewBody("hello", [], true), {
  text: "hello",
  rules: [],
  only_rules: true,
});

const draft = {find: "x", regex: false, replace: "y", test: "a x", enabled: false};
assert.deepEqual(VC.draftPreviewBody(draft), {
  text: "a x",
  rules: [{find: "x", regex: false, replace: "y", test: "a x", enabled: true}],
  only_rules: true,
});
assert.equal(VC.draftPreviewBody({find: "x", test: ""}).text, "sample");
"""
    )


# -- markup -----------------------------------------------------------------


def test_setting_row_reuses_the_settings_component_and_docs_link() -> None:
    _run(
        """
const html = VC.settingRowHtml({
  key: "audio.tts_normalize",
  description: "Rewrite symbols",
  help: "Long help text",
  reference_url: VC.VOICE_DOCS_URL + "#text-cleanup",
  value: false,
  type: "bool",
});
assert.ok(html.includes('class="settings-row" data-row-key="audio.tts_normalize"'));
assert.ok(html.includes('data-setting-key="audio.tts_normalize"'));
assert.ok(html.includes('class="settings-help-btn"'));
assert.ok(html.includes('class="settings-help-popover"'));
assert.ok(html.includes("Long help text"));
assert.ok(html.includes("#text-cleanup"));
assert.ok(!html.includes(" checked"));

const on = VC.settingRowHtml({
  key: "audio.tts_normalize",
  description: "d",
  help: "h",
  reference_url: VC.VOICE_DOCS_URL + "#text-cleanup",
  value: "true",
  type: "bool",
});
assert.ok(on.includes(" checked"));

const escaped = VC.settingRowHtml({
  key: "audio.tts_normalize",
  description: "<b>bold</b>",
  help: "<i>help</i>",
  reference_url: "javascript:alert(1)",
  value: true,
  type: "bool",
});
assert.ok(!escaped.includes("<b>"));
assert.ok(!escaped.includes("<i>"));
assert.ok(!escaped.includes("javascript:"), "only http(s) reference links are rendered");
"""
    )


def test_groups_table_renders_examples_and_switches() -> None:
    _run(
        """
const groups = [
  {id: "units", label: "units", description: "Size units", example: "120ms", result: "120 milliseconds"},
  {id: "dates", label: "dates", description: "ISO dates", example: "2026-10-16", result: "October 16th, 2026"},
];
const html = VC.groupsTableHtml(groups, ["dates"], true);
assert.ok(html.includes('data-vc-group="units"'));
assert.ok(html.includes('data-vc-group="dates"'));
assert.ok(html.includes("120ms"));
assert.ok(html.includes("120 milliseconds"));
assert.ok(html.includes("\\u2192"));
assert.equal((html.match(/ checked/g) || []).length, 1, "the disabled group is the only unchecked one");
assert.ok(html.includes("Size units"));

const readonly = VC.groupsTableHtml(groups, [], false);
assert.ok(readonly.includes(" disabled"));
assert.ok(!readonly.includes('data-vc-group="units" checked'));

const empty = VC.groupsTableHtml([], [], true);
assert.ok(empty.includes("No cleanup groups"));
"""
    )


def test_rules_table_renders_every_column_and_the_just_added_pill() -> None:
    _run(
        """
const limits = VC.DEFAULT_LIMITS;
const rules = [
  {find: "k8s", regex: false, replace: "kubernetes", test: "to k8s", enabled: true},
  {find: "<b>", regex: true, replace: "", test: "", enabled: false},
];
const html = VC.rulesTableHtml(rules, true, 0, limits);
assert.ok(html.includes(">text<"));
assert.ok(html.includes(">regex<"));
assert.ok(html.includes("just added"));
assert.ok(html.includes('data-vc-rule-edit="0"'));
assert.ok(html.includes('data-vc-rule-delete="1"'));
assert.ok(html.includes('data-vc-rule-toggle="0"'));
assert.ok(html.includes('data-vc-example="0"'));
assert.ok(html.includes("to k8s"));
assert.ok(!html.includes("<b>"), "a rule's find is escaped, not injected");
assert.ok(html.includes("&lt;b&gt;"));

const readonly = VC.rulesTableHtml(rules, false, -1, limits);
assert.ok(!readonly.includes("data-vc-rule-edit"));
assert.ok(!readonly.includes("data-vc-rule-delete"));
assert.ok(!readonly.includes("just added"));
assert.ok(readonly.includes(" disabled"));

const empty = VC.rulesTableHtml([], true, -1, limits);
assert.ok(empty.includes("No custom rewrite rules yet."));
"""
    )


# -- switches wait for their save -------------------------------------------
#
# Every switch in a table PUTs that table's whole list, built from the stored
# state.  A second flip before the first answer would send a list without the
# first change, and whichever PUT landed last would win.

_SWITCH_STUBS = """
import assert from 'node:assert/strict';
const DISABLED_KEY = "audio.tts_cleanup_disabled";
const RULES_KEY = "audio.tts_rewrite_rules";
const toasts = [];
const showToast = (text, kind) => toasts.push([text, kind || ""]);
const puts = [];
let pending = null;
const putSetting = (key, value) => {
  puts.push([key, value]);
  return new Promise((resolve, reject) => { pending = {resolve, reject}; });
};
const toggleDisabled = (disabled, id, on) =>
  on ? disabled.filter((x) => x !== id) : disabled.concat([id]);
const parseDisabled = (raw) => JSON.parse(raw);
const serializeRules = (rules) => JSON.stringify(rules);
const parseRules = (raw) => JSON.parse(raw);
const _groupIds = () => ["units", "dates", "paths"];
// `server` is what is stored.  A load reads it at once and is answered when the
// test calls the function that `loads` holds for it.
const NORMALIZE_KEY = "audio.tts_normalize";
const SETTINGS_URL = "/settings", SCHEMA_URL = "/schema", META_URL = "/meta";
const server = {};
const loads = [];
const _getJson = (url) => {
  if (url !== SETTINGS_URL) return Promise.resolve({});
  const settings = Object.keys(server).map((key) => ({key, value: server[key]}));
  return new Promise((resolve) => loads.push(() => resolve({settings})));
};
const _setLoadError = () => {};
// Confirmed at once, unless a test wants to answer the dialog itself.
const dialog = {wait: false, confirm: null};
const showConfirmModal = (title, prose, label, action) => {
  if (dialog.wait) dialog.confirm = action;
  else action();
};
const sampleFor = () => "";
const _groups = () => [];
const _limits = () => ({max_rules: 100});
const validateRuleDraft = () => "";
const _text = (value) => String(value || "");
const draft = {find: "added", regex: false, replace: "", test: "", enabled: true};
const draftPreviewBody = (rule) => rule;
// What the check of a draft gets when the session has ended.
const _previewRequest = () => Promise.reject(new Error("auth"));
const _draftFromFields = () => ({...draft});
const errors = [];
const _showShelfError = (root, message) => { if (message) errors.push(message); };
const _showFindError = () => {}, _setFindMode = () => {}, _syncDraft = () => {};
const settingRowHtml = () => "", MASTER_FALLBACK_HELP = "", VOICE_DOCS_URL = "";
globalThis.window = {TurnstoneHatch: {setBusy() {}, openShelf() {}, closeShelf() {}}};
globalThis.document = {createElement: () => ({})};
const field = () => ({
  value: "", options: [],
  set innerHTML(_html) { this.options = []; },
  appendChild(option) { this.options.push(option.textContent); },
  hasAttribute: () => false, setAttribute() {}, focus() {},
});
let writable = true;
const _canWrite = () => writable;
const _loadExamples = () => {};
const _schedulePreview = () => {};
const groupsTableHtml = () => "";
const rulesTableHtml = () => "";
const drain = async () => { for (let i = 0; i < 3; i++) await new Promise(setImmediate); };
const settle = async () => { while (loads.length) { loads.shift()(); await drain(); } };  // oldest first

// A table of three controls of one kind.  A render swaps in three fresh ones, which is
// what replacing the table's markup does on the page.  The New button stays.
function makeRoot(selector) {
  const fresh = () => ["units", "dates", "paths"].map((id) => ({
    checked: true,
    disabled: !writable,
    getAttribute: () => id,
  }));
  const root = {
    inputs: fresh(),
    newRule: {disabled: false},
    renders: 0,
    _vc: {
      seq: 0,
      shown: 0,
      els: new Proxy({}, {get: (els, name) => (els[name] ||= field())}),
      holds: {},
      writable,
      schema: {},
      disabled: [],
      rules: [0, 1, 2].map((i) => ({find: "f" + i, regex: false, replace: "", test: "", enabled: true})),
      justAddedIndex: -1,
    },
    querySelector: (sel) => (sel === "#voice-cleanup-new" ? root.newRule : {}),
    querySelectorAll: (sel) => sel.split(", ").flatMap((one) => {
      if (one === "#voice-cleanup-new") return [root.newRule];
      return one === selector ? root.inputs : [];
    }),
  };
  root.fresh = fresh;
  return root;
}
let current = null;
const setSafeHtml = (el) => {
  if (el.options) return;                    // the form's preview, not a table
  current.inputs = current.fresh();
  current.renders++;
};
const held = (root) => root.inputs.map((input) => input.disabled);
"""

_SWITCH_SOURCES = (
    "function _save(root, key, value) {",
    "function _syncControls(root, key) {",
    "function _hold(root, key, by) {",
    "function _renderMaster(root) {",
    "function _renderGroups(root) {",
    "function _renderRules(root) {",
    "function _render(root) {",
    "function _saveNormalize(root, input) {",
    "function _saveGroup(root, input) {",
    "function _saveRuleEnabled(root, index, input) {",
    "function _goneText(rule) {",
    "function findRule(rules, rule, index) {",
    "function positionOptions(rules, editIndex) {",
    "function applyRuleAt(rules, editIndex, position, rule) {",
    "function _deleteRule(root, index) {",
    "function _fillPositions(root, index) {",
    "function _openShelf(root, index) {",
    "function _saveDraft(root) {",
    "function _setSubmitState(root) {",
    "function _runDraftPreview(root, seq) {",
    "function _load(root) {",
)


def _run_switches(body: str) -> None:
    source = _JS.read_text(encoding="utf-8")
    parts = [extract_braced(source, signature) for signature in _SWITCH_SOURCES]
    result = run_node_source(_SWITCH_STUBS + "\n".join(parts) + "\n" + body)
    assert result.returncode == 0, result.stderr


def test_a_group_switch_holds_every_group_switch_until_its_save_returns() -> None:
    _run_switches(
        """
const root = current = makeRoot("[data-vc-group]");
root.inputs[1].checked = false;
_saveGroup(root, root.inputs[1]);
assert.deepEqual(held(root), [true, true, true]);
assert.deepEqual(puts, [["audio.tts_cleanup_disabled", '["dates"]']]);

// The tab is shown again while the save is out: the table is redrawn from a
// list that may predate the write, and its switches still wait.
_renderGroups(root);
assert.equal(root.renders, 1);
assert.deepEqual(held(root), [true, true, true]);

pending.resolve({value: '["dates"]'});
await drain();
assert.deepEqual(root._vc.disabled, ["dates"]);
assert.equal(root.renders, 2);
assert.deepEqual(held(root), [false, false, false], "the redraw after the save hands them back");
"""
    )


def test_a_refused_group_save_hands_the_switches_back() -> None:
    _run_switches(
        """
const root = current = makeRoot("[data-vc-group]");
const flipped = root.inputs[1];
flipped.checked = false;
_saveGroup(root, flipped);
pending.reject(new Error("nope"));
await drain();
assert.equal(flipped.checked, true, "the stored list did not change");
assert.deepEqual(held(root), [false, false, false]);
assert.deepEqual(toasts, [["Error: nope", "error"]]);
// And a later redraw does not hold them again.
_renderGroups(root);
assert.deepEqual(held(root), [false, false, false]);
"""
    )


def test_a_rule_switch_holds_every_rule_switch_until_its_save_returns() -> None:
    _run_switches(
        """
const root = current = makeRoot("[data-vc-rule-toggle]");
root.inputs[2].checked = false;
_saveRuleEnabled(root, 2, root.inputs[2]);
assert.deepEqual(held(root), [true, true, true]);
assert.equal(puts.length, 1);
assert.equal(JSON.parse(puts[0][1])[2].enabled, false);

_renderRules(root);
assert.deepEqual(held(root), [true, true, true]);

pending.resolve({value: puts[0][1]});
await drain();
assert.equal(root._vc.rules[2].enabled, false);
assert.deepEqual(held(root), [false, false, false]);
"""
    )


def test_a_refused_rule_save_hands_the_switches_back() -> None:
    _run_switches(
        """
const root = current = makeRoot("[data-vc-rule-toggle]");
const flipped = root.inputs[0];
flipped.checked = false;
_saveRuleEnabled(root, 0, flipped);
pending.reject(new Error("nope"));
await drain();
assert.equal(flipped.checked, true);
assert.deepEqual(held(root), [false, false, false]);
assert.equal(root._vc.rules[0].enabled, true);
"""
    )


def test_every_rule_control_waits_while_the_rules_are_being_saved() -> None:
    """A change to a rule sends the whole list, built from the one on the page.  Only
    the switches waited for a save, and only for a switch's: with a slow save a second
    delete was sent with the first rule still in it, and that rule was back."""
    _run_switches(
        """
const changes = {
  "a switch": (root) => _saveRuleEnabled(root, 0, {checked: false}),
  "a delete": (root) => _deleteRule(root, 0),
  "the form": (root) => { _openShelf(root, null); _saveDraft(root); },
};
const waiting = (root) => {
  const all = held(root).concat(root.newRule.disabled);
  assert.ok(all.every((x) => x === all[0]), "all of them or none: " + all);
  return all[0];
};
for (const kind of ["toggle", "edit", "delete"]) {
  for (const name of Object.keys(changes)) {
    const what = name + ", seen from the " + kind + " buttons";
    const root = current = makeRoot("[data-vc-rule-" + kind + "]");
    server[RULES_KEY] = JSON.stringify(root._vc.rules);
    assert.equal(waiting(root), false, what);
    changes[name](root);
    assert.equal(waiting(root), true, what);
    _renderRules(root);                    // the tab is shown again meanwhile
    assert.equal(waiting(root), true, what + ": after a redraw");
    pending.reject(new Error("nope"));
    await drain();
    assert.equal(waiting(root), false, what + ": refused");
    changes[name](root);
    pending.resolve({value: puts.at(-1)[1]});
    await drain();
    assert.equal(waiting(root), false, what + ": saved");

    // A load crosses the save, so the page reads again: until then its rules may lack
    // some that are stored.
    changes[name](root);
    _load(root);
    pending.resolve({value: puts.at(-1)[1]});
    await drain();
    assert.equal(waiting(root), true, what + ": the page has to read again");
    await settle();
    assert.equal(waiting(root), false, what + ": read again");
  }
}

// Groups and rules are two lists: neither waits for the other.
let root = current = makeRoot("[data-vc-group]");
_saveRuleEnabled(root, 0, {checked: false});
assert.deepEqual(held(root), [false, false, false]);
root = current = makeRoot("[data-vc-rule-edit]");
_saveGroup(root, root.inputs[0]);
assert.equal(waiting(root), false);
"""
    )


def test_the_master_switch_waits_for_its_save() -> None:
    _run_switches(
        """
const root = current = makeRoot(`[data-setting-key="${NORMALIZE_KEY}"]`);
for (const settled of [() => pending.reject(new Error("nope")), () => pending.resolve({value: false})]) {
  const input = root.inputs[0];
  input.checked = false;
  _saveNormalize(root, input);
  assert.deepEqual(held(root), [true, true, true]);
  _renderMaster(root);                     // the tab is shown again meanwhile
  assert.deepEqual(held(root), [true, true, true]);
  settled();
  await drain();
  assert.deepEqual(held(root), [false, false, false]);
}
assert.equal(root._vc.normalize, false);
"""
    )


def test_a_redraw_does_not_hand_a_reader_the_controls() -> None:
    _run_switches(
        """
for (const [selector, draw] of [
  [`[data-setting-key="${NORMALIZE_KEY}"]`, _renderMaster],
  ["[data-vc-group]", _renderGroups],
  ["[data-vc-rule-toggle]", _renderRules],
]) {
  writable = true;
  const root = current = makeRoot(selector);
  writable = false;
  _render(root);
  assert.deepEqual(held(root), [true, true, true], selector);
  assert.equal(root.newRule.hidden, true);
  draw(root);
  assert.deepEqual(held(root), [true, true, true], selector);
}
"""
    )


def test_a_save_that_finds_the_session_ended_leaves_the_controls_usable() -> None:
    """The sign-in code forgets the permissions as such a save is refused, and after
    signing in nothing draws the page again.  Locked at that moment, the controls stayed
    locked until the tab was opened again."""
    _run_switches(
        """
for (const [selector, save] of [
  [`[data-setting-key="${NORMALIZE_KEY}"]`, (root) => _saveNormalize(root, root.inputs[0])],
  ["[data-vc-group]", (root) => _saveGroup(root, root.inputs[0])],
  ["[data-vc-rule-toggle]", (root) => _saveRuleEnabled(root, 0, root.inputs[0])],
  ["[data-vc-rule-delete]", (root) => _deleteRule(root, 0)],
]) {
  writable = true;
  const root = current = makeRoot(selector);
  _render(root);
  save(root);
  writable = false;
  pending.reject(new Error("auth"));
  await drain();
  writable = true;                         // signed in again
  assert.deepEqual(held(root), [false, false, false], selector);
}
"""
    )


def test_a_draft_check_that_finds_the_session_ended_leaves_the_form_usable() -> None:
    """The form checks what is typed on the server, and runs into the same refusal."""
    _run_switches(
        """
const root = current = makeRoot("[data-vc-rule-edit]");
_render(root);
Object.assign(root._vc, {draft: {...draft}, draftSeq: 1});
_runDraftPreview(root, 1);
writable = false;
await drain();
writable = true;                           // signed in again
assert.equal(root._vc.els.submit.disabled, false);
writable = false;
_render(root);                             // drawn for a reader
_setSubmitState(root);
assert.equal(root._vc.els.submit.disabled, true);
"""
    )


def test_a_load_from_before_a_save_does_not_undo_it() -> None:
    """The tab is loaded again on every show, with the old lists still on the page.
    A save could finish while that load was out, and the load's older lists then
    replaced the saved one.  Every save sends its whole list, so the next one
    removed the first change from the server too."""
    _run_switches(
        """
const root = current = makeRoot("[data-vc-group]");
server[NORMALIZE_KEY] = true;
server[DISABLED_KEY] = "[]";
server[RULES_KEY] = JSON.stringify(root._vc.rules);
const answer = async () => {               // the save on its way is stored and confirmed
  const [key, value] = puts[puts.length - 1];
  server[key] = value;
  pending.resolve({value});
  await drain();
};
// Each time: the tab is shown again, one change is saved, only then the load answers.
const during = async (change) => {
  _load(root);
  change();
  await answer();
  loads.shift()();
  await drain();
};
const off = () => JSON.parse(server[DISABLED_KEY]);
const rules = () => JSON.parse(server[RULES_KEY]).map((rule) => rule.find + (rule.enabled ? "" : " off"));

await during(() => { root.inputs[0].checked = false; _saveGroup(root, root.inputs[0]); });
assert.deepEqual(root._vc.disabled, ["units"], "the page keeps what was saved");
await settle();
root.inputs[1].checked = false;
_saveGroup(root, root.inputs[1]);
await answer();
assert.deepEqual(off(), ["units", "dates"], "the next save carries the first change");

await during(() => _saveRuleEnabled(root, 0, {checked: false}));
await during(() => _saveRuleEnabled(root, 1, {checked: false}));
assert.deepEqual(rules(), ["f0 off", "f1 off", "f2"]);
await during(() => { _openShelf(root, null); _saveDraft(root); });
await during(() => _deleteRule(root, 2));
assert.deepEqual(rules(), ["f0 off", "f1 off", "added"]);
assert.equal(root._vc.rules.length, 3, "the deleted rule does not come back");

await during(() => _saveNormalize(root, {checked: false}));
assert.equal(root._vc.normalize, false);

await settle();
server[DISABLED_KEY] = "[]";
_load(root);
await settle();
assert.deepEqual(root._vc.disabled, [], "a load from after the save still counts");
"""
    )


def test_a_change_the_page_missed_is_not_undone_by_its_next_save() -> None:
    """When a save and a load are out together, dropping the load is not enough: it
    may be the only one that brings a rule added elsewhere, and a save's late answer
    puts its own list over a newer one.  The page then has to read again.  It kept the
    rules it had, and the next change to them removed the new one from the server."""
    _run_switches(
        """
const start = async () => {
  const root = current = makeRoot("[data-vc-group]");
  server[NORMALIZE_KEY] = true;
  server[DISABLED_KEY] = "[]";
  server[RULES_KEY] = JSON.stringify(root._vc.rules);
  _load(root);
  await settle();
  return root;
};
const store = () => { const [key, value] = puts[puts.length - 1]; server[key] = value; };
const confirm = async () => { pending.resolve({value: puts[puts.length - 1][1]}); await drain(); };
const elsewhere = () => {
  server[RULES_KEY] = JSON.stringify(JSON.parse(server[RULES_KEY]).concat([{find: "theirs", enabled: true}]));
};
const finds = (rules) => rules.map((rule) => rule.find + (rule.enabled ? "" : " off"));
// What the page shows once all is answered, and what its next change leaves on the server.
const check = async (root, want, message) => {
  await settle();
  assert.deepEqual(finds(root._vc.rules), want, message + ": the page");
  _saveRuleEnabled(root, 1, {checked: false});
  store();
  await confirm();
  await settle();
  const next = want.map((find, i) => (i === 1 ? find + " off" : find));
  assert.deepEqual(finds(JSON.parse(server[RULES_KEY])), next, message + ": after the next change");
};

let root = await start();
elsewhere();
_load(root);                               // the only load that brings the new rule
root.inputs[0].checked = false;
_saveGroup(root, root.inputs[0]);          // another setting is saved while it is out
store();
await confirm();
await check(root, ["f0", "f1", "f2", "theirs"], "a group switched during the load");
assert.deepEqual(root._vc.disabled, ["units"]);

root = await start();
_saveRuleEnabled(root, 0, {checked: false});
store();                                   // stored at once, answered late
elsewhere();
_load(root);
await settle();
await confirm();
await check(root, ["f0 off", "f1", "f2", "theirs"], "a save answered after a newer load");

root = await start();
_saveRuleEnabled(root, 0, {checked: false});
_load(root);                               // reads the rules before the save is stored
store();
await confirm();
await check(root, ["f0 off", "f1", "f2"], "a load that overtook the save");

root = await start();
_saveRuleEnabled(root, 0, {checked: false});
store();
await confirm();
assert.equal(loads.length, 0, "a save on its own needs no load");
"""
    )


def test_the_delete_dialog_and_the_edit_form_keep_to_the_rule_they_were_opened_for() -> None:
    """Both remembered the row number.  A load that lands while one is open can bring a
    list without an earlier rule, and the number then means the rule after the one that
    was picked: confirming deleted that one, and saving wrote over it."""
    _run_switches(
        """
dialog.wait = true;
server[NORMALIZE_KEY] = true;
server[DISABLED_KEY] = "[]";
const rules = (...finds) => JSON.stringify(finds.map((find) => ({
  find, regex: false, replace: "as before", test: "", enabled: true,
})));
const stored = () => JSON.parse(server[RULES_KEY]).map((rule) => rule.find + ": " + rule.replace);
const root = current = makeRoot("[data-vc-rule-edit]");
// What another window leaves on the server, loaded here.
const show = async (...finds) => {
  server[RULES_KEY] = rules(...finds);
  _load(root);
  await settle();
  puts.length = 0;
};
const answer = async () => {
  server[RULES_KEY] = puts[0][1];
  pending.resolve({value: puts[0][1]});
  await drain();
};
const gone = "\u201cf1\u201d has been changed or deleted in the meantime";

await show("f0", "f1", "f2");
_deleteRule(root, 1);
await show("f1", "f2");
dialog.confirm();
await answer();
assert.deepEqual(stored(), ["f2: as before"]);

await show("f0", "f1", "f2");
_deleteRule(root, 1);
await show("f0", "f2");
dialog.confirm();
assert.deepEqual(puts, [], "nothing is deleted in its place");
assert.deepEqual(toasts.pop(), [gone, "warn"]);

// The form names a position too.  It is offered again for the list as it is now.
Object.assign(draft, {find: "f1", replace: "changed"});
await show("f0", "f1", "f2");
_openShelf(root, 1);
await show("f1", "f2", "f3");
_saveDraft(root);
assert.deepEqual(puts, []);
assert.match(errors.pop(), /rules have changed.*Check the position/);
const position = root._vc.els.position;
assert.deepEqual(position.options, ["First, before rule 1", "After 1 \u00b7 f2", "After 2 \u00b7 f3 (last)"]);
assert.equal(position.value, "0", "where the rule is now");
_saveDraft(root);
await answer();
assert.deepEqual(stored(), ["f1: changed", "f2: as before", "f3: as before"]);

await show("f0", "f1", "f2");
_openShelf(root, 1);
await show("f0", "f2");
_saveDraft(root);
_saveDraft(root);                          // and pressing again does not get past it
assert.deepEqual(puts, []);
assert.deepEqual(errors.splice(0), [gone, gone]);

// A new rule: the last place is not the last one any more.
Object.assign(draft, {find: "new", replace: "added"});
await show("f0", "f1");
_openShelf(root, null);
await show("f0", "f1", "f2");
_saveDraft(root);
assert.equal(errors.length, 1);
_saveDraft(root);
await answer();
assert.deepEqual(stored(), ["f0: as before", "f1: as before", "f2: as before", "new: added"]);

// Loaded again without a change: nothing to ask.
await show("f0", "f1");
_openShelf(root, 0);
await show("f0", "f1");
Object.assign(draft, {find: "f0", replace: "changed"});
_saveDraft(root);
await answer();
assert.deepEqual(stored(), ["f0: changed", "f1: as before"]);
"""
    )


def test_every_save_goes_through_the_one_that_reads_again_when_needed() -> None:
    body = _JS.read_text(encoding="utf-8")
    assert body.count("putSetting(") == 2, "its definition and the call in _save"


def test_rule_type_and_example_labels() -> None:
    _run(
        """
assert.equal(VC.ruleTypeLabel({regex: false}), "text");
assert.equal(VC.ruleTypeLabel({regex: true}), "regex");
assert.equal(VC.exampleText({test: "to k8s"}, "to kubernetes"), "to k8s \\u2192 to kubernetes");
assert.equal(VC.exampleText({test: ""}, "ignored"), "\\u2014");
assert.equal(VC.exampleText({test: "x"}, null), "x \\u2192 \\u2026");
"""
    )


def test_sample_for_appends_one_enabled_rule_test_line() -> None:
    _run(
        """
assert.equal(VC.sampleFor([]), VC.SAMPLE_TEXT);
assert.equal(
  VC.sampleFor([{find: "x", test: "Ticket DT-1412", enabled: false}]),
  VC.SAMPLE_TEXT,
  "a switched-off rule is not exercised by the sample",
);
assert.equal(
  VC.sampleFor([{find: "x", test: "Please reboot the node", enabled: true}]),
  VC.SAMPLE_TEXT + "\\n\\nPlease reboot the node",
);
// A test line already present is not appended twice.
assert.equal(
  VC.sampleFor([{find: "x", test: "Deploy v1.8.5 to the 32GB box", enabled: true}]),
  VC.SAMPLE_TEXT,
);
"""
    )
