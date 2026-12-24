"""Behavioral tests for the Admin › Voice › Dictionary slice
(``turnstone/console/static/voice_dictionary.js``): the tolerant reader, the
legacy ``audio.tts_pronunciations`` import, the list/notice markup, form
validation and the settings PUT body, driven through ``node``.

The DOM instance (shelf fields, click wiring) is browser-verified only: the
node harness has no DOMParser.  Everything the list derives from data is a
pure function and pinned here.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests._js_harness_helpers import extract_braced, node_skip, run_node_source

pytestmark = node_skip

_ROOT = Path(__file__).resolve().parents[1]
_DICTIONARY_JS = _ROOT / "turnstone/console/static/voice_dictionary.js"

_HARNESS = """
import assert from 'node:assert/strict';
globalThis.window = globalThis;
globalThis.document = {createElement: function () { return {}; }};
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
const VD = globalThis.TurnstoneVoiceDictionary;
%(body)s
"""


def _run(body: str) -> None:
    source = _HARNESS % {
        "src": _DICTIONARY_JS.read_text(encoding="utf-8"),
        "body": body,
    }
    result = run_node_source(source)
    assert result.returncode == 0, result.stderr


# -- module surface ---------------------------------------------------------


def test_module_exposes_the_entry_point_and_pure_helpers() -> None:
    _run(
        """
assert.equal(typeof window.loadVoiceDictionary, "function");
for (const name of [
  "parseEntries",
  "canonicalJson",
  "parseLegacyPronunciations",
  "importLegacyEntries",
  "importEntries",
  "sayAs",
  "rowsHtml",
  "renderHtml",
  "splitAlsoHears",
  "validateEntry",
  "putSetting",
  "parseBuiltinTerms",
  "parseTermsOff",
  "nextTermsOff",
  "overrideFor",
  "termsOffJson",
  "builtinRowsHtml",
  "builtinSectionHtml",
]) {
  assert.equal(typeof VD[name], "function", name + " must be exposed for the harness");
}
assert.equal(VD.MAX_ENTRIES, 200);
"""
    )


def test_contract_strings_and_shelf_copy_are_present() -> None:
    """The settings keys, permission scope, shelf tags, hint copy and the
    hatch/confirm entry points the Voice shell must find."""
    body = _DICTIONARY_JS.read_text(encoding="utf-8")
    for needle in [
        "audio.voice_dictionary",
        "audio.tts_pronunciations",
        "audio.tts_builtin_terms_off",
        "/v1/api/admin/voice/meta",
        "#built-in-terms",
        "Built in",
        "technical terms Turnstone ships; add an entry with the same term to override, "
        "or switch one off",
        '"admin.settings"',
        "used by every model",
        "only for models that accept IPA; others use the respelling",
        "When a transcript contains one of these as a whole phrase, it becomes",
        "DCT-NEW",
        "DCT-EDIT",
        "window.TurnstoneHatch.openShelf",
        "window.TurnstoneHatch.setBusy",
        "showConfirmModal",
        "data-vd-import",
    ]:
        assert needle in body, f"voice_dictionary.js lost {needle!r}"


# -- dictionary: tolerant parse --------------------------------------------


def test_parse_entries_degrades_bad_json_to_empty() -> None:
    _run(
        """
for (const raw of ["", "   ", "not json", "{}", "42", "null", '"x"']) {
  assert.deepEqual(VD.parseEntries(raw), [], JSON.stringify(raw));
}
assert.deepEqual(VD.parseEntries(undefined), []);
"""
    )


def test_parse_entries_defaults_missing_fields() -> None:
    _run(
        """
assert.deepEqual(
  VD.parseEntries(JSON.stringify([{term: " SQL ", respelling: " sequel "}])),
  [{
    term: "SQL",
    kind: "respelling",
    respelling: "sequel",
    ipa: "",
    match_case: false,
    also_hears: [],
  }],
);
"""
    )


def test_parse_entries_skips_bad_entries_and_keeps_good_ones() -> None:
    _run(
        """
const items = [
  "nope",
  {term: ""},
  {term: "x".repeat(101), respelling: "y"},
  {term: "lonely"},
  {term: "A", kind: "ssml", respelling: "x"},
  {term: "B", kind: "ipa", respelling: "engine ex"},  // ipa is required for this kind
  {term: "C", respelling: "x", match_case: "yes"},
  {term: "D", respelling: "x", also_hears: "Bay A"},
  {term: "E", respelling: "x", also_hears: ["ok", 3]},
  {term: "SQL", respelling: "sequel", also_hears: []},
];
assert.deepEqual(
  VD.parseEntries(JSON.stringify(items)).map((entry) => entry.term),
  ["SQL"],
);
"""
    )


def test_parse_entries_drops_ipa_from_respelling_entries() -> None:
    _run(
        """
const got = VD.parseEntries(JSON.stringify([{
  term: "BAA",
  kind: "respelling",
  respelling: "B A A",
  ipa: "/x/",
  match_case: true,
  also_hears: ["Bay A"],
}]));
assert.equal(got[0].ipa, "");
assert.equal(got[0].match_case, true);
"""
    )


def test_parse_entries_later_duplicate_wins_and_takes_the_later_position() -> None:
    _run(
        """
const got = VD.parseEntries(JSON.stringify([
  {term: "sql", respelling: "S Q L", match_case: false},
  {term: "SQL", respelling: "sequel", match_case: false},
  {term: "SQL", respelling: "ess cue ell", match_case: true},
]));
// case-insensitive "sql"/"SQL" collide; the case-sensitive one is distinct
assert.deepEqual(
  got.map((entry) => [entry.term, entry.respelling, entry.match_case]),
  [["SQL", "sequel", false], ["SQL", "ess cue ell", true]],
);

// Python's tolerant parser re-inserts, so a replaced entry moves to the end.
const moved = VD.parseEntries(JSON.stringify([
  {term: "a", respelling: "one"},
  {term: "b", respelling: "two"},
  {term: "A", respelling: "three"},
]));
assert.deepEqual(moved.map((entry) => entry.term), ["b", "A"]);
"""
    )


def test_match_case_entries_that_differ_only_in_case_are_both_kept() -> None:
    """The server stores both, as each matches text the other does not.  The page took
    them for one entry and dropped the first, and its next save removed it for good."""
    _run(
        """
const got = VD.parseEntries(JSON.stringify([
  {term: "SQL", respelling: "sequel", match_case: true},
  {term: "sql", respelling: "S Q L", match_case: true},
  {term: "SQL", respelling: "ess cue ell", match_case: true},
  {term: "sql", respelling: "whatever its case"},
]));
assert.deepEqual(
  got.map((entry) => [entry.term, entry.respelling]),
  [["sql", "S Q L"], ["SQL", "ess cue ell"], ["sql", "whatever its case"]],
);
"""
    )


def test_parse_entries_caps_entries_and_also_hears() -> None:
    _run(
        """
const many = Array.from({length: 210}, (_, i) => ({term: "t" + i, respelling: "r"}));
assert.equal(VD.parseEntries(JSON.stringify(many)).length, 200);

const manyHears = VD.parseEntries(JSON.stringify([{
  term: "x",
  respelling: "y",
  also_hears: Array.from({length: 15}, (_, i) => "h" + i),
}]));
assert.equal(manyHears[0].also_hears.length, 10);
"""
    )


# -- legacy pronunciations --------------------------------------------------


def test_parse_legacy_pronunciations_ignores_comments_blanks_and_bad_lines() -> None:
    _run(
        """
const raw = [
  "# SQL is the old spelling",
  "",
  "SQL = sequel",
  "  nginx = engine ex  ",
  "broken line",
  "empty =",
  "= nothing",
  "too-long = " + "x".repeat(101),
].join("\\n");
assert.deepEqual(VD.parseLegacyPronunciations(raw), [
  {term: "SQL", respelling: "sequel"},
  {term: "nginx", respelling: "engine ex"},
]);
assert.deepEqual(VD.parseLegacyPronunciations(""), []);
"""
    )


def test_parse_legacy_pronunciations_later_line_wins_and_keys_stay_distinct() -> None:
    _run(
        """
assert.deepEqual(VD.parseLegacyPronunciations("SQL = sequel\\nSQL = ess cue ell"), [
  {term: "SQL", respelling: "ess cue ell"},
]);
// The server's parser keys this setting case-sensitively, so `SQL` and `sql`
// are two lines there; the import folds them case-insensitively.
assert.equal(VD.parseLegacyPronunciations("SQL = a\\nsql = b").length, 2);
"""
    )


def test_import_skips_terms_already_in_the_dictionary() -> None:
    _run(
        """
const existing = [
  {term: "SQL", kind: "respelling", respelling: "sequel", ipa: "", match_case: false, also_hears: []},
];
const legacy = VD.parseLegacyPronunciations(
  "# comment\\nSQL = ess cue ell\\nsql = ess cue ell\\nnginx = engine ex\\nBAA = B A A",
);
const result = VD.importLegacyEntries(existing, legacy);
assert.equal(result.overflow, false);
assert.equal(result.added, 2);
assert.deepEqual(result.entries.map((entry) => entry.term), ["SQL", "nginx", "BAA"]);
assert.deepEqual(result.entries[1], {
  term: "nginx",
  kind: "respelling",
  respelling: "engine ex",
  ipa: "",
  match_case: false,
  also_hears: [],
});
assert.equal(existing.length, 1, "the input list is not mutated");
"""
    )


def test_import_refuses_to_overflow_the_200_entry_cap() -> None:
    _run(
        """
const entry = (term) => ({
  term,
  kind: "respelling",
  respelling: "r",
  ipa: "",
  match_case: false,
  also_hears: [],
});
const legacy = VD.parseLegacyPronunciations("a = one\\nb = two");

const full = Array.from({length: 199}, (_, i) => entry("t" + i));
const over = VD.importLegacyEntries(full, legacy);
assert.equal(over.overflow, true);
assert.equal(over.added, 0);
assert.equal(over.entries.length, 199, "an overflowing import leaves the list alone");

const room = Array.from({length: 198}, (_, i) => entry("t" + i));
const fits = VD.importLegacyEntries(room, legacy);
assert.equal(fits.overflow, false);
assert.equal(fits.added, 2);
assert.equal(fits.entries.length, 200);
"""
    )


def test_import_folds_legacy_case_variants_with_the_later_line_winning() -> None:
    _run(
        """
// Read-aloud lower-cases legacy keys before applying them, so `sql` and
// `SQL` were always one term whose last line won.
const legacy = VD.parseLegacyPronunciations("sql = ess cue ell\\nSQL = sequel");
const result = VD.importLegacyEntries([], legacy);
assert.equal(result.added, 1);
assert.equal(result.entries.length, 1);
assert.equal(result.entries[0].term, "sql");
assert.equal(result.entries[0].respelling, "sequel");
"""
    )


def test_canonical_json_uses_the_contract_field_order() -> None:
    _run(
        """
assert.equal(
  VD.canonicalJson([{
    term: "SQL",
    kind: "respelling",
    respelling: "sequel",
    ipa: "",
    match_case: false,
    also_hears: ["S Q L"],
  }]),
  '[{"term":"SQL","kind":"respelling","respelling":"sequel","ipa":"","match_case":false,"also_hears":["S Q L"]}]',
);
"""
    )


# -- form state -------------------------------------------------------------


def test_split_also_hears_trims_and_drops_blanks() -> None:
    _run(
        """
assert.deepEqual(VD.splitAlsoHears(" Bay A, ,bay ah ,"), ["Bay A", "bay ah"]);
assert.deepEqual(VD.splitAlsoHears(""), []);
assert.deepEqual(VD.splitAlsoHears(undefined), []);
"""
    )


def test_entry_from_fields_trims_and_drops_ipa_outside_the_ipa_kind() -> None:
    _run(
        """
assert.deepEqual(
  VD.entryFromFields({
    term: "  SQL ",
    kind: "respelling",
    respelling: " sequel ",
    ipa: "/x/",
    match_case: true,
    also_hears: ["S Q L"],
  }),
  {
    term: "SQL",
    kind: "respelling",
    respelling: "sequel",
    ipa: "",
    match_case: true,
    also_hears: ["S Q L"],
  },
);
assert.equal(
  VD.entryFromFields({term: "nginx", kind: "ipa", respelling: "engine ex", ipa: " /x/ "}).ipa,
  "/x/",
);
// An unknown/missing kind falls back to the universal respelling form.
assert.equal(VD.entryFromFields({term: "x", kind: "ssml"}).kind, "respelling");
"""
    )


def test_validate_entry_matches_the_contract() -> None:
    _run(
        """
const base = {term: "x", kind: "respelling", respelling: "y", ipa: "", match_case: false, also_hears: []};
assert.equal(VD.validateEntry(base), "");
assert.equal(VD.validateEntry({...base, respelling: "", also_hears: ["ex"]}), "");
assert.equal(VD.validateEntry({...base, kind: "ipa", respelling: "", ipa: "/x/"}), "");

assert.match(VD.validateEntry({...base, term: "  "}), /Term/);
assert.match(VD.validateEntry({...base, kind: "ipa", respelling: "", ipa: ""}), /IPA/);
assert.match(VD.validateEntry({...base, respelling: ""}), /respelling|also hears/i);
assert.match(VD.validateEntry({...base, also_hears: Array(11).fill("h")}), /10/);
"""
    )


def test_say_as_labels_ipa_entries_and_dictation_only_entries() -> None:
    _run(
        """
const entry = (kw) => Object.assign({
  term: "x", kind: "respelling", respelling: "y", ipa: "", match_case: false, also_hears: [],
}, kw);
assert.equal(VD.sayAs(entry({})), "y");
assert.equal(VD.sayAs(entry({kind: "ipa", respelling: "engine ex", ipa: "/x/"})), "/x/ else \\u201cengine ex\\u201d");
assert.equal(VD.sayAs(entry({kind: "ipa", respelling: "", ipa: "/x/"})), "/x/");
assert.equal(VD.sayAs(entry({respelling: "", also_hears: ["cube"]})), "\\u2014");
"""
    )


# -- markup -----------------------------------------------------------------


def test_rows_render_every_column_and_respect_write_permission() -> None:
    _run(
        """
const entries = [
  {term: "BAA", kind: "respelling", respelling: "B A A", ipa: "", match_case: true, also_hears: ["Bay A", "bay ah"]},
  {term: "nginx", kind: "ipa", respelling: "engine ex", ipa: "/x/", match_case: false, also_hears: []},
  {term: "kubectl", kind: "respelling", respelling: "", ipa: "", match_case: false, also_hears: ["cube control"]},
];
const html = VD.rowsHtml(entries, true);
assert.ok(html.includes("<code>BAA</code>"), "term is monospace");
assert.ok(html.includes("Bay A, bay ah"));
assert.ok(html.includes(">Aa<"), "match_case reads as Aa");
assert.ok(html.includes("/x/ else \\u201cengine ex\\u201d"));
assert.ok(html.includes("data-vd-edit=\\"0\\""));
assert.ok(html.includes("data-vd-delete=\\"2\\""));
assert.ok(html.includes("\\u2014"), "empty also_hears and case-off read as a dash");

const readonly = VD.rowsHtml(entries, false);
assert.ok(!readonly.includes("data-vd-edit"));
assert.ok(!readonly.includes("data-vd-delete"));
assert.ok(!readonly.includes(">Edit<"));

const escaped = VD.rowsHtml([
  {term: "<b>&\\"x\\"</b>", kind: "respelling", respelling: "y", ipa: "", match_case: false, also_hears: []},
], true);
assert.ok(!escaped.includes("<b>"), "term markup is escaped, not injected");
assert.ok(escaped.includes("&lt;b&gt;"));
"""
    )


def test_render_shows_the_cap_count_empty_state_and_legacy_notice() -> None:
    _run(
        """
const empty = VD.renderHtml([], 0, true);
assert.ok(empty.includes("0 of 200 entries"));
assert.ok(empty.includes("No dictionary entries yet."));
assert.ok(empty.includes("data-vd-new"));
assert.ok(!empty.includes("legacy pronunciation"));

const two = VD.renderHtml([], 2, true);
assert.ok(two.includes("2 legacy pronunciation lines still apply"));
assert.ok(two.includes("data-vd-import"));
assert.ok(
  two.indexOf("legacy pronunciation") < two.indexOf("voice-dict-grid"),
  "the notice sits above the column headers and the list",
);

const one = VD.renderHtml([], 1, true);
assert.ok(one.includes("1 legacy pronunciation line still applies"));

const readonly = VD.renderHtml([], 2, false);
assert.ok(!readonly.includes("data-vd-new"), "read-only users get no New entry control");
assert.ok(!readonly.includes("data-vd-import"), "read-only users get no Import control");
assert.ok(readonly.includes("legacy pronunciation"), "the notice itself still informs them");
"""
    )


# -- built-in terms ---------------------------------------------------------


def test_parse_builtin_terms_reads_the_meta_payload_tolerantly() -> None:
    _run(
        """
for (const meta of [null, undefined, {}, {builtin_terms: "nope"}, {builtin_terms: 3}]) {
  assert.deepEqual(VD.parseBuiltinTerms(meta), [], JSON.stringify(meta));
}
assert.deepEqual(
  VD.parseBuiltinTerms({
    builtin_terms: [
      {term: " YAML ", respelling: " yammel "},
      "nope",
      {term: ""},
      {term: "x".repeat(101), respelling: "y"},
      {term: "JSON", respelling: 3},
      {term: "kubectl"},
      {term: "YAML", respelling: "why-am-ell"},
    ],
  }),
  [
    {term: "YAML", respelling: "yammel"},
    {term: "JSON", respelling: ""},
    {term: "kubectl", respelling: ""},
  ],
  "bad rows are skipped, a missing respelling is blank and a duplicate term keeps the first",
);
"""
    )


def test_parse_terms_off_mirrors_parse_builtin_terms_off() -> None:
    _run(
        """
const allowed = ["YAML", "JSON"];
for (const raw of ["", "   ", "not json", "{}", "42", "null"]) {
  assert.deepEqual(VD.parseTermsOff(raw, allowed), [], JSON.stringify(raw));
}
assert.deepEqual(
  VD.parseTermsOff('["JSON", "nope", "YAML", "JSON", 3]', allowed),
  ["JSON", "YAML"],
  "unknown names and non-strings are dropped; the list keeps its order and de-dupes",
);
assert.deepEqual(
  VD.parseTermsOff('["json"]', allowed),
  [],
  "the setting keys terms exactly, as the server validator does",
);
assert.deepEqual(VD.parseTermsOff('["YAML"]', undefined), []);
"""
    )


def test_next_terms_off_switches_one_term_without_mutating_the_input() -> None:
    _run(
        """
const before = ["JSON"];
const off = VD.nextTermsOff(before, "YAML", false);
assert.deepEqual(off, ["JSON", "YAML"], "switching off appends, keeping the stored order");
assert.deepEqual(before, ["JSON"], "the input list is not mutated");

assert.deepEqual(
  VD.nextTermsOff(off, "JSON", true),
  ["YAML"],
  "switching one on removes just that term",
);
assert.deepEqual(
  VD.nextTermsOff(["YAML"], "YAML", false),
  ["YAML"],
  "switching an already-off term off again does not duplicate it",
);
assert.deepEqual(VD.nextTermsOff(undefined, "YAML", false), ["YAML"]);
"""
    )


def test_override_for_matches_the_read_aloud_precedence() -> None:
    _run(
        """
const entry = (kw) => Object.assign({
  term: "YAML", kind: "respelling", respelling: "yammel", ipa: "",
  match_case: false, also_hears: [],
}, kw);

assert.equal(VD.overrideFor("YAML", []), null);
assert.equal(VD.overrideFor("YAML", [entry({term: "yaml"})]).term, "yaml",
  "without match_case the comparison is case-insensitive");
assert.equal(VD.overrideFor("YAML", [entry({term: "yaml", match_case: true})]), null,
  "match_case only overrides the exact spelling");
assert.equal(VD.overrideFor("YAML", [entry({term: "YAML", match_case: true})]).term, "YAML");
assert.equal(VD.overrideFor("YAML", [entry({term: "YAML", respelling: ""})]), null,
  "a dictation-only entry says nothing aloud, so it cannot override the respelling");
assert.equal(VD.overrideFor("", [entry({})]), null);

const first = entry({term: "yaml", respelling: "one"});
const later = entry({term: "Yaml", respelling: "two"});
assert.equal(VD.overrideFor("YAML", [first, later]).respelling, "two",
  "a later matching entry wins, as it does in the read-aloud merge");
"""
    )


def test_builtin_rows_reuse_the_entry_columns_and_mark_overrides() -> None:
    _run(
        """
const builtins = [
  {term: "YAML", respelling: "yammel"},
  {term: "JSON", respelling: "jay-son"},
];
const rows = VD.builtinRowsHtml(builtins, ["JSON"], [], true);
assert.ok(rows.includes("<code>YAML</code>"), "the term is monospace like an entry");
assert.ok(rows.includes("built-in"), "the type column carries the built-in pill");
assert.ok(rows.includes("yammel"));
assert.ok(rows.includes("data-vd-term=\\"YAML\\""));
assert.equal((rows.match(/checked/g) || []).length, 1, "JSON is off, YAML is on");
assert.ok(rows.includes("\\u2014"), "dictation and case columns read as a dash");

const entry = {
  term: "yaml", kind: "respelling", respelling: "why", ipa: "",
  match_case: false, also_hears: [],
};
const overridden = VD.builtinRowsHtml(builtins, [], [entry], true);
assert.ok(overridden.includes("overridden by your entry"));

const readonly = VD.builtinRowsHtml(builtins, [], [], false);
assert.ok(readonly.includes("disabled"), "a read-only user sees the state but cannot flip it");
assert.ok(readonly.includes("checked"));

const escaped = VD.builtinRowsHtml(
  [{term: "<b>&\\"x\\"</b>", respelling: "<i>y</i>"}], [], [], true);
assert.ok(!escaped.includes("<b>"), "built-in term markup is escaped");
assert.ok(!escaped.includes("<i>"), "respelling markup is escaped");
"""
    )


def test_render_places_the_built_in_section_below_the_entries() -> None:
    _run(
        """
const builtins = [{term: "YAML", respelling: "yammel"}];
const loaded = VD.renderHtml([], 0, true, {
  terms: builtins, termsOff: [], error: "",
});
assert.ok(loaded.includes("Built in"));
assert.ok(loaded.includes("technical terms Turnstone ships; add an entry with the same term to override, or switch one off"));
assert.ok(loaded.includes("#built-in-terms"), "the section help links to the docs anchor");
assert.ok(loaded.includes("data-vd-term=\\"YAML\\""));
assert.ok(
  loaded.indexOf("No dictionary entries yet.") < loaded.indexOf("Built in"),
  "the built-in section sits below the operator's list",
);

const failed = VD.renderHtml([], 0, true, {
  terms: [], termsOff: [], error: "Built-in terms could not be loaded.",
});
assert.ok(failed.includes("Built in"), "the section still names itself when meta fails");
assert.ok(failed.includes("Built-in terms could not be loaded."));
assert.ok(!failed.includes("data-vd-term"));

// A legacy call without the optional state renders exactly the old list.
const legacy = VD.renderHtml([], 0, true);
assert.ok(!legacy.includes("Built in"));
"""
    )


# -- built-in switches wait for their save ----------------------------------
#
# A switch PUTs the whole off-list, built from the stored state, so every
# switch waits for the answer.  The tab loader runs on every show; a load that
# lands while the save is out redraws the switches, and they must still wait.

_SWITCH_STUBS = """
import assert from 'node:assert/strict';
const TERMS_OFF_KEY = "audio.tts_builtin_terms_off";
const toasts = [];
const showToast = (text, kind) => toasts.push([text, kind || ""]);
const puts = [];
let pending = null;
const putSetting = (key, value) => {
  puts.push([key, value]);
  return new Promise((resolve, reject) => { pending = {resolve, reject}; });
};
const nextTermsOff = (off, term, on) => (on ? off.filter((t) => t !== term) : off.concat([term]));
const termsOffJson = (off) => JSON.stringify(off);
const parseLegacyPronunciations = () => [];
const renderHtml = () => "";
const canWrite = () => true;
const openShelf = () => {};
const deleteEntry = () => {};
const runImport = () => {};
let loads = 0;
const loadVoiceDictionary = () => { loads++; };
const drain = async () => { for (let i = 0; i < 3; i++) await new Promise(setImmediate); };

// A panel with two built-in switches.  A redraw swaps in two fresh, enabled
// ones, which is what replacing the panel's markup does on the page.
const fresh = () => ["JSON", "YAML"].map((term) => ({
  checked: true,
  disabled: false,
  getAttribute: () => term,
  addEventListener: () => {},
}));
const panel = {
  inputs: fresh(),
  querySelector: () => null,
  querySelectorAll: (selector) => {
    assert.equal(selector, "[data-vd-term]");
    return panel.inputs;
  },
};
const setSafeHtml = (target) => { target.inputs = fresh(); };
const held = () => panel.inputs.map((input) => input.disabled);
"""


def _run_switches(body: str) -> None:
    source = _DICTIONARY_JS.read_text(encoding="utf-8")
    # The module's own state, as declared, so the slices below find it.
    state = re.findall(r"^  let _\w+ = [^;\n]*;$", source, re.MULTILINE)
    assert "  let _termsOff = [];" in state
    parts = [
        extract_braced(source, signature)
        for signature in (
            "function render() {",
            "function saveBuiltinTerm(input) {",
            "function setBuiltinSwitchesDisabled(disabled) {",
        )
    ]
    result = run_node_source(
        _SWITCH_STUBS + "\n".join(state + parts) + "\n_panel = panel;\n" + body
    )
    assert result.returncode == 0, result.stderr


def test_a_reload_during_a_built_in_save_keeps_the_switches_waiting() -> None:
    _run_switches(
        """
render();
const flipped = panel.inputs[0];
flipped.checked = false;
saveBuiltinTerm(flipped);
assert.deepEqual(puts, [["audio.tts_builtin_terms_off", '["JSON"]']]);
assert.deepEqual(held(), [true, true]);

// The tab is shown again: its load lands while the save is still out.
render();
assert.deepEqual(held(), [true, true], "a redraw during the save handed the switches back");

pending.resolve({});
await drain();
assert.equal(loads, 1, "the save re-reads the stored list");
render(); // that reload lands
assert.deepEqual(held(), [false, false]);
"""
    )


def test_a_refused_built_in_save_hands_the_switches_back() -> None:
    _run_switches(
        """
render();
const flipped = panel.inputs[1];
flipped.checked = false;
saveBuiltinTerm(flipped);
pending.reject(new Error("nope"));
await drain();
assert.equal(flipped.checked, true, "the stored list did not change");
assert.deepEqual(held(), [false, false]);
assert.deepEqual(toasts, [["Error: nope", "error"]]);
render();
assert.deepEqual(held(), [false, false]);
"""
    )


# -- settings writes --------------------------------------------------------


def test_terms_off_json_is_the_full_list_body() -> None:
    _run(
        """
assert.equal(VD.termsOffJson(["JSON", "YAML"]), '["JSON","YAML"]');
assert.equal(VD.termsOffJson([]), "[]");
assert.equal(VD.termsOffJson(undefined), "[]");
"""
    )


def test_put_setting_sends_the_settings_envelope() -> None:
    _run(
        """
const calls = [];
globalThis.authFetch = (url, init) => {
  calls.push({url, init});
  return Promise.resolve({ok: true, json: async () => ({})});
};
const value = VD.canonicalJson([{
  term: "SQL", kind: "respelling", respelling: "sequel", ipa: "", match_case: false, also_hears: [],
}]);
await VD.putSetting("audio.voice_dictionary", value);
assert.equal(calls.length, 1);
assert.equal(calls[0].url, "/v1/api/admin/settings/audio.voice_dictionary");
assert.equal(calls[0].init.method, "PUT");
assert.deepEqual(calls[0].init.headers, {"Content-Type": "application/json"});
assert.deepEqual(JSON.parse(calls[0].init.body), {value});
"""
    )


def test_put_setting_surfaces_the_servers_error_text() -> None:
    _run(
        """
globalThis.authFetch = () => Promise.resolve({
  ok: false,
  json: async () => ({error: "audio.voice_dictionary: entry 1: duplicate term 'SQL'"}),
});
await assert.rejects(
  () => VD.putSetting("audio.voice_dictionary", "[]"),
  /entry 1: duplicate term 'SQL'/,
);
"""
    )


def test_import_writes_the_dictionary_then_clears_the_legacy_key() -> None:
    _run(
        """
const calls = [];
globalThis.authFetch = (url, init) => {
  calls.push({url, body: JSON.parse(init.body)});
  return Promise.resolve({ok: true, json: async () => ({})});
};
const existing = [];
const result = await VD.importEntries(
  existing,
  "# old\\nSQL = sequel\\nnginx = engine ex",
);
assert.deepEqual(calls.map((call) => call.url), [
  "/v1/api/admin/settings/audio.voice_dictionary",
  "/v1/api/admin/settings/audio.tts_pronunciations",
]);
assert.deepEqual(JSON.parse(calls[0].body.value).map((entry) => entry.term), ["SQL", "nginx"]);
assert.equal(calls[1].body.value, "");
assert.equal(result.imported, 2);
assert.equal(result.skipped, 0);
"""
    )


def test_import_stops_after_a_refused_dictionary_write() -> None:
    _run(
        """
const calls = [];
globalThis.authFetch = (url, init) => {
  calls.push(url);
  return Promise.resolve({
    ok: false,
    json: async () => ({error: "audio.voice_dictionary: entry 2: duplicate term 'SQL'"}),
  });
};
await assert.rejects(
  () => VD.importEntries([], "SQL = sequel\\nSQL = ess cue ell"),
  /duplicate term/,
);
assert.deepEqual(calls, ["/v1/api/admin/settings/audio.voice_dictionary"]);
"""
    )


def test_import_refuses_to_start_when_it_would_overflow_the_cap() -> None:
    _run(
        """
const calls = [];
globalThis.authFetch = (url) => {
  calls.push(url);
  return Promise.resolve({ok: true, json: async () => ({})});
};
const existing = Array.from({length: 200}, (_, i) => ({
  term: "t" + i, kind: "respelling", respelling: "r", ipa: "", match_case: false, also_hears: [],
}));
await assert.rejects(() => VD.importEntries(existing, "a = one"), /200/);
assert.deepEqual(calls, [], "nothing is written when the import cannot fit");
"""
    )


# -- the list, its dialog and its form ---------------------------------------
#
# The shipped page on stand-ins for its panel and its form.  The panel's buttons are
# read from the markup it is given, so every redraw replaces them.  `server` is what is
# stored; a request waits in `requests` until the test has it answered.

_PAGE = r"""
const KEY = "audio.voice_dictionary", LEGACY = "audio.tts_pronunciations";
const SETTINGS = "/v1/api/admin/settings";
const server = {}, toasts = [];
let requests = [];
globalThis.authFetch = (url, init) => new Promise((resolve) => {
  const settings = init ? [] : Object.keys(server).map((key) => ({key, value: server[key]}));
  const reply = (ok, data) => resolve({ok, json: async () => data});
  requests.push({
    save: !!init,
    refuse: () => reply(false, {error: "refused"}),
    answer() {
      if (init) server[decodeURIComponent(url.slice(SETTINGS.length + 1))] = JSON.parse(init.body).value;
      reply(true, url === SETTINGS ? {settings} : {});
    },
  });
});
const drain = async () => { for (let i = 0; i < 5; i++) await new Promise(setImmediate); };
const settle = async () => { while (requests.length) { requests.shift().answer(); await drain(); } };
const answerLoads = async () => {
  const loads = requests.filter((request) => !request.save);
  requests = requests.filter((request) => request.save);
  for (const load of loads) load.answer();
  await drain();
};

let buttons = [];
const find = (selector) => {
  const kinds = Array.from(selector.matchAll(/data-vd-(\w+)/g), (m) => m[1]);
  return buttons.filter((button) => kinds.includes(button.kind));
};
const panel = {
  querySelector: (selector) => (selector === ".voice-dict-list" ? panel : find(selector)[0] || null),
  querySelectorAll: find,
};
globalThis.setSafeHtml = (el, html) => {
  if (el !== panel) return;
  const markup = html.matchAll(/data-vd-(new|import|edit|delete)(?:="(\d+)")?/g);
  buttons = Array.from(markup, ([, kind, index]) => ({
    kind,
    disabled: false,
    getAttribute: () => index,
    addEventListener(_type, listener) { this.press = listener; },
  }));
};
const press = (kind, index = 0) => {
  const button = buttons.filter((b) => b.kind === kind)[index];
  if (!button.disabled) button.press();
};
const waiting = () => {
  const all = buttons.map((button) => button.disabled);
  return all.every((x) => x === all[0]) ? all[0] : all;
};

const element = () => ({
  value: "", classList: {add() {}, remove() {}, contains: () => true},
  addEventListener(_type, listener) { this.press = listener; },
  querySelectorAll: () => [], setAttribute() {}, focus() {},
});
const field = {};
const form = {...element(), isConnected: true, busy: false, hasAttribute: () => form.busy};
let mounted = false, formOpen = false, confirmed = null;
globalThis.document = {
  createElement: () => ({firstElementChild: form}),
  getElementById: (id) => {
    if (id === "voice-dict-shelf") return mounted ? form : null;
    return (field[id.replace("voice-dict-", "")] ||= element());
  },
};
const container = {
  ...element(), closest: () => container, querySelector: () => panel, appendChild() { mounted = true; },
};
form.parentElement = container;
globalThis.TurnstoneHatch = {
  openShelf() { formOpen = true; },
  closeShelf() { formOpen = false; },
  setBusy(_form, busy) { form.busy = busy; },
};
globalThis.showConfirmModal = (_title, _message, _label, action) => { confirmed = action; };
globalThis.showToast = (text) => toasts.push(text);
globalThis.hasPermission = () => true;

const store = (...entries) => {
  server[KEY] = JSON.stringify(entries.map((entry) => ({respelling: "as before", ...entry})));
};
const stored = () => VD.parseEntries(server[KEY]).map((entry) => entry.term + ": " + entry.respelling);
// What another window leaves on the server, loaded here.
const show = async (...terms) => {
  store(...terms.map((term) => ({term})));
  loadVoiceDictionary(container);
  await settle();
};
"""


def test_the_delete_dialog_and_the_edit_form_keep_to_the_entry_they_were_opened_for() -> None:
    """Both remembered the row number.  A load that lands while one is open can bring a
    list without an earlier entry, and the number then means the entry after the one
    that was picked: confirming deleted that one, and saving wrote over it."""
    _run(
        _PAGE
        + """
await show("ADO", "SQL", "YAML");
press("delete", 1);
await show("sql", "YAML");
confirmed();
await settle();
assert.deepEqual(stored(), ["YAML: as before"]);

await show("ADO", "SQL", "YAML");
press("edit", 1);
await show("sql", "YAML");
field.respelling.value = "sequel";
field["shelf-save"].press();
await settle();
assert.deepEqual(stored(), ["SQL: sequel", "YAML: as before"]);

// Two entries for one term, told apart by "match case" alone: the one picked is deleted,
// whether it has become the first of the two or is still the second.
const any = {term: "SQL", respelling: "sequel"}, exact = {...any, match_case: true, respelling: "S Q L"};
for (const now of [[exact, any], [any, exact]]) {
  store(any, exact);
  loadVoiceDictionary(container);
  await settle();
  press("delete", 1);
  store(...now);
  loadVoiceDictionary(container);
  await settle();
  confirmed();
  await settle();
  assert.deepEqual(stored(), ["SQL: sequel"]);
}

// The entry itself is gone: say so, and change nothing.
await show("ADO", "SQL", "YAML");
press("delete", 1);
await show("ADO", "YAML");
confirmed();
assert.equal(requests.length, 0);
assert.equal(toasts.pop(), "\u201cSQL\u201d is no longer in the list");

await show("ADO", "SQL", "YAML");
press("edit", 1);
await show("ADO", "YAML");
field["shelf-save"].press();
assert.equal(requests.length, 0);
assert.equal(field["shelf-error"].textContent, "\u201cSQL\u201d is no longer in the list");
assert.ok(formOpen, "what was typed is still there");
"""
    )


def test_the_list_buttons_wait_while_a_change_is_being_saved() -> None:
    """A change sends the whole list, built from the one on the page.  With a slow save
    a second delete was sent with the first entry still in it, and that entry was back.
    So the buttons wait for the answer, also when the list is drawn again meanwhile."""
    _run(
        _PAGE
        + """
server[LEGACY] = "nginx = engine ex";       // so there is something to import
await show("ADO", "SQL", "YAML");
assert.deepEqual(new Set(buttons.map((b) => b.kind)), new Set(["new", "import", "edit", "delete"]));
assert.equal(waiting(), false);

press("delete", 0);
confirmed();
assert.equal(waiting(), true);
loadVoiceDictionary(container);             // the tab is shown again, and its load is quicker
await answerLoads();
assert.equal(buttons.length, 8);
assert.equal(waiting(), true, "a redraw during the save handed the buttons back");
press("delete", 1);
confirmed = null;
await settle();
assert.equal(waiting(), false);
press("delete", 0);
confirmed();
await settle();
assert.deepEqual(stored(), ["YAML: as before"], "both deletes are stored");

press("import");                            // two saves: the entries, then the old lines
assert.equal(waiting(), true);
requests.shift().answer();
await drain();
assert.equal(waiting(), true);
await settle();
assert.equal(server[LEGACY], "");
assert.equal(waiting(), false);

press("delete", 0);
confirmed();
requests.shift().refuse();
await drain();
assert.equal(toasts.pop(), "Error: refused");
assert.equal(waiting(), false);

press("new");
field.term.value = "k8s";
field.respelling.value = "kates";
field["shelf-save"].press();
field["shelf-save"].press();                // pressed twice, sent once
assert.equal(requests.length, 1);
requests.shift().refuse();
await drain();
assert.equal(waiting(), false);
field["shelf-save"].press();
await settle();
assert.deepEqual(stored(), ["YAML: as before", "nginx: engine ex", "k8s: kates"]);
assert.ok(!formOpen);
"""
    )
