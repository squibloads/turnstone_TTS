"""Voice Styles tab (Admin › Voice): the pure helpers behind the list and shelf.

``turnstone/console/static/voice_styles.js`` is a classic script; its pure
helpers are exposed under ``window.TurnstoneVoiceStyles`` so they run under
node without a DOM.  The mount/render/shelf wiring is DOM-only and
browser-verified; what is pinned here is parsing, display state, draft
validation and the two "which setting do we also write" decisions.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests._js_harness_helpers import extract_braced, node_skip, run_node_source

pytestmark = node_skip

_JS = Path(__file__).resolve().parents[1] / "turnstone" / "console" / "static" / "voice_styles.js"


def _eval(expr: str) -> Any:
    src = (
        "global.window = global;\n"
        + _JS.read_text(encoding="utf-8")
        + "\nconst VS = global.TurnstoneVoiceStyles;\n"
        + f"const out = ({expr});\n"
        + "process.stdout.write(JSON.stringify(out === undefined ? null : out));\n"
    )
    result = run_node_source(src)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# -- parsing the stored setting (tolerant, mirrors voice_config.parse_styles) --


def test_parse_styles_degrades_to_empty_on_bad_json() -> None:
    raws = ["", "   ", "not json", "{}", "42", "null", '"x"']
    expr = "[" + ",".join(f"VS.parseStyles({json.dumps(raw)})" for raw in raws) + "]"
    assert _eval(expr) == [[] for _ in raws]


def test_parse_styles_skips_bad_entries_and_defaults_missing_fields() -> None:
    raw = json.dumps(
        [
            "nope",
            {"name": ""},
            {"name": "x" * 41},
            {"name": "Long", "instruction": "y" * 501},
            {"name": "Bad", "in_menu": "no"},
            {"name": "Calm", "instruction": " Be calm. "},
            {"name": "calm", "instruction": "Later wins.", "in_menu": False},
            {"name": "Hidden", "instruction": "", "in_menu": False},
        ]
    )
    assert _eval(f"VS.parseStyles({json.dumps(raw)})") == [
        {"name": "calm", "instruction": "Later wins.", "in_menu": False},
        {"name": "Hidden", "instruction": "", "in_menu": False},
    ]


def test_parse_styles_caps_the_list_but_later_duplicates_still_win() -> None:
    many = [{"name": f"style {i}", "instruction": "", "in_menu": True} for i in range(20)]
    many.append({"name": "STYLE 3", "instruction": "later", "in_menu": False})
    many.append({"name": "style 20", "instruction": "", "in_menu": True})
    raw = json.dumps(many)
    got = _eval(f"VS.parseStyles({json.dumps(raw)})")
    assert len(got) == 20
    assert got[-1]["name"] == "STYLE 3"
    assert got[-1]["instruction"] == "later"
    assert [s["name"] for s in got].count("style 20") == 0


# -- the list's display state -------------------------------------------------


def test_style_rows_mark_the_default_case_insensitively() -> None:
    styles = [
        {"name": "Professional", "instruction": "Be calm.", "in_menu": True},
        {"name": "Plain", "instruction": "", "in_menu": False},
    ]
    rows = _eval(f"VS.styleRows({json.dumps(styles)}, ' professional ')")
    assert rows[0]["isDefault"] is True
    assert rows[1]["isDefault"] is False
    assert rows[0]["inMenu"] is True
    assert rows[0]["inMenuText"] == "yes"
    assert rows[1]["inMenuText"] == "\u2014"
    assert rows[0]["instructionText"] == "Be calm."
    assert rows[1]["instructionText"] == "(no instruction)"
    assert _eval(f"VS.styleRows({json.dumps(styles)}, '')")[0]["isDefault"] is False


# -- draft validation and normalization --------------------------------------


def test_validate_draft_requires_a_name_and_enforces_the_caps() -> None:
    assert _eval("VS.validateDraft({name: '', instruction: ''}, [], null)") == "Name is required"
    assert _eval("VS.validateDraft({name: '  Calm  '}, [], null)") is None
    long_name = json.dumps("x" * 41)
    assert "40" in _eval(f"VS.validateDraft({{name: {long_name}}}, [], null)")
    long_instruction = json.dumps("y" * 501)
    assert "500" in _eval(
        f"VS.validateDraft({{name: 'A', instruction: {long_instruction}}}, [], null)"
    )


def test_validate_draft_rejects_duplicate_names_except_the_edited_row() -> None:
    styles = [{"name": "Calm", "instruction": "", "in_menu": True}]
    assert "already exists" in _eval(
        f"VS.validateDraft({{name: 'calm'}}, {json.dumps(styles)}, null)"
    )
    assert _eval(f"VS.validateDraft({{name: 'CALM'}}, {json.dumps(styles)}, 0)") is None


def test_validate_draft_caps_new_styles_but_not_edits() -> None:
    styles = [{"name": f"style {i}", "instruction": "", "in_menu": True} for i in range(20)]
    assert "20" in _eval(f"VS.validateDraft({{name: 'new'}}, {json.dumps(styles)}, null)")
    assert _eval(f"VS.validateDraft({{name: 'renamed'}}, {json.dumps(styles)}, 0)") is None


def test_apply_draft_trims_and_replaces_or_appends_without_mutating() -> None:
    styles = [{"name": "Calm", "instruction": "old", "in_menu": True}]
    out = _eval(
        f"VS.applyDraft({json.dumps(styles)}, 0, "
        "{name: ' Pro ', instruction: '  later  ', in_menu: false})"
    )
    assert out == [{"name": "Pro", "instruction": "later", "in_menu": False}]
    assert _eval(f"VS.applyDraft({json.dumps(styles)}, null, {{name: 'Plain'}})") == [
        {"name": "Calm", "instruction": "old", "in_menu": True},
        {"name": "Plain", "instruction": "", "in_menu": True},
    ]
    assert styles == [{"name": "Calm", "instruction": "old", "in_menu": True}]


def test_serialize_styles_emits_the_wire_shape() -> None:
    out = _eval("VS.serializeStyles([{name: 'Calm', instruction: 'Be calm.', in_menu: false}])")
    assert json.loads(out) == [{"name": "Calm", "instruction": "Be calm.", "in_menu": False}]


# -- which tts_style write follows a styles save -----------------------------


def test_default_update_for_create_and_existing_styles() -> None:
    cases = [
        # current default, old name, new name, default ticked -> tts_style write
        ("", None, "Calm", True, "Calm"),
        ("", None, "Calm", False, None),
        ("Professional", "Professional", "Pro", True, "Pro"),
        ("professional", "Professional", "Plain", False, ""),
        ("Professional", "Social", "Social", False, None),
        ("Professional", "Social", "Friendly", True, "Friendly"),
        ("", "Professional", "Pro", False, None),
        ("Professional", "Professional", "Pro", False, ""),
    ]
    expr = "["
    for current, old, new, ticked, _ in cases:
        expr += (
            "VS.defaultUpdateFor("
            + f"{json.dumps(current)}, {json.dumps(old)}, {json.dumps(new)}, "
            + ("true" if ticked else "false")
            + "),"
        )
    expr += "]"
    assert _eval(expr) == [expected for *_, expected in cases]


def test_delete_update_clears_the_default_only_for_the_deleted_style() -> None:
    styles = [
        {"name": "Calm", "instruction": "", "in_menu": True},
        {"name": "Plain", "instruction": "", "in_menu": True},
    ]
    out = _eval(f"VS.deleteUpdate({json.dumps(styles)}, ' plain ', 1)")
    assert out == {
        "styles": [{"name": "Calm", "instruction": "", "in_menu": True}],
        "clearDefault": True,
    }
    out = _eval(f"VS.deleteUpdate({json.dumps(styles)}, 'Calm', 1)")
    assert out["clearDefault"] is False
    assert len(out["styles"]) == 1


def test_save_plan_carries_the_whole_list_then_the_default_choice() -> None:
    styles = [
        {"name": "Professional", "instruction": "Be calm.", "in_menu": True},
        {"name": "Plain", "instruction": "", "in_menu": True},
    ]
    # Create a style and tick Default: the list blob plus the new default name.
    created = _eval(
        f"VS.savePlan({json.dumps(styles)}, null, "
        "{name: ' Calm ', instruction: '  Softly.  ', in_menu: true}, "
        "'Professional', true)"
    )
    assert json.loads(created["stylesValue"]) == [
        {"name": "Professional", "instruction": "Be calm.", "in_menu": True},
        {"name": "Plain", "instruction": "", "in_menu": True},
        {"name": "Calm", "instruction": "Softly.", "in_menu": True},
    ]
    assert created["defaultStyle"] == "Calm"

    # Rename the default: the list carries the new name and tts_style follows.
    renamed = _eval(
        f"VS.savePlan({json.dumps(styles)}, 0, "
        "{name: 'Pro', instruction: 'Be calm.', in_menu: true}, "
        "'professional', true)"
    )
    assert json.loads(renamed["stylesValue"])[0]["name"] == "Pro"
    assert renamed["defaultStyle"] == "Pro"

    # Editing a non-default with Default unticked leaves tts_style alone.
    untouched = _eval(
        f"VS.savePlan({json.dumps(styles)}, 1, "
        "{name: 'Plain', instruction: '', in_menu: false}, "
        "'Professional', false)"
    )
    assert untouched["defaultStyle"] is None

    # Unticking Default on the default style clears it.
    cleared = _eval(
        f"VS.savePlan({json.dumps(styles)}, 0, "
        "{name: 'Professional', instruction: 'Be calm.', in_menu: true}, "
        "'Professional', false)"
    )
    assert cleared["defaultStyle"] == ""


# -- the save wiring: what the editor remembers after a write ----------------

# Stand-ins for the DOM and the settings API, so the shipped load and save
# paths can run sliced out of the script's closure.  `server` is what is stored;
# a load reads it at once and is answered when the test calls the function that
# `loads` holds for it.  With `log.hold` a save waits in `saves` as well, and the
# test says when it is stored and when it is answered.
_WIRING_STUBS = r"""
const { parseStyles, serializeStyles, styleRows, validateDraft, savePlan, deleteUpdate, indexOfStyle } = VS;
const STYLES_KEY = "audio.tts_styles", DEFAULT_KEY = "audio.tts_style", SETTINGS_URL = "/settings";
const log = { puts: [], toasts: [], confirms: [], errors: [], refuse: false, hold: false };
const server = {}, loads = [], saves = [];
const _putSetting = (key, value) => {
  log.puts.push(key);
  if (log.refuse) return Promise.reject(new Error("refused"));
  const store = () => { server[key] = value; };
  if (log.hold) return new Promise((resolve) => saves.push({ store, answer: () => resolve({ value }) }));
  store();
  return Promise.resolve({ value });
};
const _deleteSetting = (key) => new Promise((resolve) => saves.push({
  store: () => { delete server[key]; }, answer: () => resolve({}),
}));
const authFetch = () => {
  const settings = Object.keys(server).map((key) => ({ key, value: server[key], source: "storage" }));
  return new Promise((resolve) => loads.push((ok = true) =>
    resolve({ ok, json: () => Promise.resolve({ settings }) })));
};
// The buttons of the list come with its markup; the toolbar's stay.
const button = () => ({ disabled: false });
const setSafeHtml = (list) => { list.rows = [button(), button()]; };
const _storedValue = (data, fallback) => (data && typeof data.value === "string" ? data.value : fallback);
const _canEdit = () => true;
const _syncChrome = () => true, _rowHtml = () => "", _syncCounter = () => {};
const _refreshSettings = () => {}, _clearError = () => {};
const _showError = (root, message) => log.errors.push(message);
const showToast = (text) => log.toasts.push(text);
const _confirm = (root, title, prose, label, action) => { log.confirms.push(title); log.confirmed = action; };
window.TurnstoneHatch = { setBusy() {}, openShelf() {}, closeShelf() {} };
const drain = async () => { for (let i = 0; i < 4; i++) await new Promise(setImmediate); };
const settle = async () => { while (loads.length) { loads.shift()(); await drain(); } };  // oldest first
const mkRoot = (styles) => {
  const list = { rows: [button(), button()] }, toolbar = [button(), button()];
  return {
    querySelector: (sel) => (sel === "[data-vs-list]" ? list : null),
    querySelectorAll: (sel) => (sel === "[data-vs-action]" ? [...toolbar, ...list.rows] : []),
    _vs: {
      styles, defaultName: "", stylesSource: "default", editing: null, saving: 0, seq: 0, shown: 0, loadedOnce: true,
      els: { shelf: { hasAttribute: () => false, setAttribute() {} }, title: {}, tag: {}, submit: {},
             name: { value: "Calm", focus() {} }, instruction: { value: "Be calm." },
             inMenu: { checked: true }, default: { checked: false } },
    },
  };
};
"""


def _run_wiring(body: str) -> Any:
    script = _JS.read_text(encoding="utf-8")
    wiring = "".join(
        extract_braced(script, signature)
        for signature in (
            "  function _syncButtons(root) {",
            "  function _hold(root, by) {",
            "  function _save(root, key, value) {",
            "  function _render(root) {",
            "  function _load(root) {",
            "  function _goneText(style) {",
            "  function _openShelf(root, index) {",
            "  function _submit(root) {",
            "  function _makeDefault(root, index) {",
            "  function _deleteStyle(root, index) {",
            "  function _confirmDelete(root, index) {",
            "  function _resetStyles(root) {",
            "  function _confirmReset(root) {",
        )
    )
    src = (
        "global.window = global;\n"
        + script
        + "\nconst VS = global.TurnstoneVoiceStyles;\n"
        + _WIRING_STUBS
        + wiring
        + f"\n(async () => {{\n{body}\n}})().catch((e) => {{ console.error(e); process.exit(1); }});"
    )
    result = run_node_source(src)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_reset_is_offered_once_a_save_has_stored_the_styles() -> None:
    """The list starts on the built-in defaults, where Reset has nothing to remove
    and says so.  The first create or delete stores an override, so Reset has to
    ask from then on.  It used to keep refusing until the tab was reopened."""
    out = _run_wiring(
        """
const created = mkRoot([]);
_confirmReset(created);                       // still the defaults: nothing to reset
_submit(created); await drain();
_confirmReset(created);
const one = JSON.stringify([{ name: "Plain", instruction: "", in_menu: true }]);
const deleted = mkRoot(parseStyles(one));
_deleteStyle(deleted, 0); await drain();
_confirmReset(deleted);
log.refuse = true;
const refused = mkRoot(parseStyles(one));
_deleteStyle(refused, 0); await drain();
console.log(JSON.stringify({ puts: log.puts, toasts: log.toasts, confirms: log.confirms,
  sources: [created._vs.stylesSource, deleted._vs.stylesSource, refused._vs.stylesSource] }));
"""
    )
    assert out["puts"] == ["audio.tts_styles"] * 3
    assert out["toasts"] == [
        "Speaking styles are already the defaults",
        "Speaking style created",
        "Speaking style deleted",
        "Error: refused",
    ]
    assert out["confirms"] == ["Reset speaking styles", "Reset speaking styles"]
    assert out["sources"] == ["storage", "storage", "default"]


def test_a_load_from_before_a_save_does_not_undo_it() -> None:
    """The tab is loaded again on every show, with the old list still on the page.
    A save could finish while that load was out, and the load's older list then
    replaced the saved one.  Every save sends the whole list, so the next one
    removed the first change from the server too."""
    out = _run_wiring(
        """
const names = () => parseStyles(server[STYLES_KEY]).map((s) => s.name);
const shown = (root) => root._vs.styles.map((s) => s.name);
server[STYLES_KEY] = JSON.stringify([{ name: "Plain" }, { name: "Slow" }]);
server[DEFAULT_KEY] = "";
const root = mkRoot([]);
_load(root); await settle();

_load(root);                                  // the tab is shown again
_submit(root); await drain();                 // "Calm" is created and stored
loads.shift()(); await drain();               // only now the older list arrives
const created = { shown: shown(root), stored: names() };
await settle();
root._vs.els.name.value = "Brisk";
_submit(root); await settle();                // the next save sends the whole list
const next = names();

_load(root);
_makeDefault(root, 2); await drain();
await settle();
const byDefault = root._vs.defaultName;

_load(root);
_deleteStyle(root, 2); await drain();         // "Calm", the default style: both are saved
await settle();
const deleted = { shown: shown(root), stored: names(), byDefault: root._vs.defaultName };

server[STYLES_KEY] = JSON.stringify([{ name: "Elsewhere" }]);
_load(root); await settle();                  // a load from after the save still counts
console.log(JSON.stringify({ created, next, byDefault, deleted, reloaded: shown(root) }));
"""
    )
    assert out == {
        "created": {"shown": ["Plain", "Slow", "Calm"], "stored": ["Plain", "Slow", "Calm"]},
        "next": ["Plain", "Slow", "Calm", "Brisk"],
        "byDefault": "Calm",
        "deleted": {
            "shown": ["Plain", "Slow", "Brisk"],
            "stored": ["Plain", "Slow", "Brisk"],
            "byDefault": "",
        },
        "reloaded": ["Elsewhere"],
    }


def test_a_change_the_page_missed_is_not_undone_by_its_next_save() -> None:
    """When a save and a load are out together, dropping the load is not enough: it
    may be the only one that brings a change made elsewhere, and a save's late answer
    puts its own list over a newer one.  The page then has to read again.  It kept the
    list it had, and its next save removed the other change from the server."""
    out = _run_wiring(
        """
const names = () => parseStyles(server[STYLES_KEY]).map((s) => s.name);
const start = async () => {
  server[STYLES_KEY] = JSON.stringify([{ name: "Plain" }, { name: "Slow" }]);
  server[DEFAULT_KEY] = "";
  const root = mkRoot([]);
  _load(root); await settle();
  return root;
};
const done = async (root) => {                // what the page shows, and what its next save leaves
  await settle();
  const shown = root._vs.styles.map((s) => s.name);
  log.hold = false;
  _submit(root); await drain(); await settle();
  return { shown, stored: names() };
};
const out = {};

let root = await start();                     // the styles were reset, and the load after that is out
server[STYLES_KEY] = JSON.stringify([{ name: "Built-in" }]);
_load(root);
_makeDefault(root, 1); await drain();
out.reset = await done(root);

root = await start();                         // a delete is stored at once and answered late
log.hold = true;
_deleteStyle(root, 0);
saves[0].store();
server[STYLES_KEY] = JSON.stringify([{ name: "Slow" }, { name: "Theirs" }]);
_load(root); await settle();
saves.shift().answer(); await drain();
out.lateAnswer = await done(root);

root = await start();                         // a load overtakes a delete that is not stored yet
log.hold = true;
_deleteStyle(root, 0);
_load(root);
saves[0].store();
saves.shift().answer(); await drain();
out.overtaken = await done(root);

root = await start();                         // nothing overlaps: no extra load
_deleteStyle(root, 0); await drain();
out.alone = loads.length;
console.log(JSON.stringify(out));
"""
    )
    assert out == {
        "reset": {"shown": ["Built-in"], "stored": ["Built-in", "Calm"]},
        "lateAnswer": {"shown": ["Slow", "Theirs"], "stored": ["Slow", "Theirs", "Calm"]},
        "overtaken": {"shown": ["Slow"], "stored": ["Slow", "Calm"]},
        "alone": 0,
    }


def test_the_delete_dialog_and_the_edit_form_keep_to_the_style_they_were_opened_for() -> None:
    """Both remembered the row number.  A load that lands while one is open can bring a
    list without an earlier style, and the number then means the style after the one
    that was picked: confirming deleted that one, and saving wrote over it."""
    out = _run_wiring(
        """
const stored = () => parseStyles(server[STYLES_KEY]).map((s) => s.name + ": " + s.instruction);
const store = (...names) => {
  server[STYLES_KEY] = JSON.stringify(names.map((name) => ({ name, instruction: "as before" })));
};
const open = async (what) => {                // for "Slow"
  store("Plain", "Slow", "Calm");
  const root = mkRoot([]);
  _load(root); await settle();
  what(root, 1);
  return root;
};
const moved = async (root, ...names) => {     // another window changes the list, and it is loaded
  store(...names);
  _load(root); await settle();
  log.puts = [];
};
const out = {};

let root = await open(_confirmDelete);
await moved(root, "slow", "Calm");
log.confirmed(); await drain();
out.deleted = stored();

root = await open(_openShelf);
await moved(root, "slow", "Calm");
root._vs.els.instruction.value = "Take your time.";
_submit(root); await drain();
out.edited = stored();

root = await open(_confirmDelete);            // the style itself is gone
await moved(root, "Plain", "Calm");
log.confirmed(); await drain();
out.goneDelete = { stored: stored(), sent: log.puts, said: log.toasts.pop() };

root = await open(_openShelf);
await moved(root, "Plain", "Calm");
_submit(root); await drain();
out.goneEdit = { stored: stored(), sent: log.puts, said: log.errors.pop() };
console.log(JSON.stringify(out));
"""
    )
    gone = {
        "stored": ["Plain: as before", "Calm: as before"],
        "sent": [],
        "said": "\u201cSlow\u201d is no longer in the list",
    }
    assert out == {
        "deleted": ["Calm: as before"],
        "edited": ["Slow: Take your time.", "Calm: as before"],
        "goneDelete": gone,
        "goneEdit": gone,
    }


def test_the_styles_buttons_wait_while_a_change_is_being_saved() -> None:
    """A change sends the whole list, built from the one on the page.  With a slow save
    a second delete was sent with the first style still in it, and that style was back.
    So the buttons wait: also after a redraw, through both saves of a change that moves
    the default, and until the list is read again where a load crossed the save."""
    out = _run_wiring(
        """
const waiting = (root) => {
  const all = root.querySelectorAll("[data-vs-action]").map((b) => b.disabled);
  return all.every((x) => x === all[0]) ? all[0] : all;
};
const start = async () => {
  server[STYLES_KEY] = JSON.stringify([{ name: "Plain" }, { name: "Slow" }]);
  server[DEFAULT_KEY] = "Slow";
  const root = mkRoot([]);
  _load(root); await settle();
  return root;
};
const answer = async () => { const save = saves.shift(); save.store(); save.answer(); await drain(); };
const out = {};
log.hold = true;

let root = await start();
const steps = [waiting(root)];
_deleteStyle(root, 0); steps.push(waiting(root));
_render(root); steps.push(waiting(root));     // the list is drawn again meanwhile
await answer(); steps.push(waiting(root));
out.deleted = steps;

root = await start();
_deleteStyle(root, 1);                        // the default style, so the default is cleared too
await answer(); out.listSaved = waiting(root);
await answer(); out.bothSaved = waiting(root);

root = await start();
_load(root);
_deleteStyle(root, 1);                        // the same, and the list is read again in between
await answer(); await settle(); out.secondIsOut = waiting(root);
await answer(); await settle(); out.allIsBack = waiting(root);

root = await start();
_load(root);
_makeDefault(root, 0);
await answer(); out.crossed = waiting(root);  // the page reads the list again
await settle(); out.readAgain = waiting(root);

root = await start();
_resetStyles(root); out.reset = [waiting(root)];
await answer(); out.reset.push(waiting(root));
await settle(); out.reset.push(waiting(root));

root = await start();
log.refuse = true;
_deleteStyle(root, 0); await drain();
out.refused = waiting(root);
console.log(JSON.stringify(out));
"""
    )
    assert out == {
        "deleted": [False, True, True, False],
        "listSaved": True,
        "bothSaved": False,
        "secondIsOut": True,
        "allIsBack": False,
        "crossed": True,
        "readAgain": False,
        "reset": [True, True, False],
        "refused": False,
    }


def test_every_styles_save_goes_through_the_one_that_reads_again_when_needed() -> None:
    body = _JS.read_text(encoding="utf-8")
    assert body.count("_putSetting(") == 2, "its definition and the call in _save"


def test_nothing_can_be_saved_before_the_stored_list_is_on_the_page() -> None:
    """A save sends the whole list.  With "New style" offered while the list had not
    loaded, or had failed to, saving one replaced every stored style with it."""
    script = _JS.read_text(encoding="utf-8")
    sliced = "".join(
        extract_braced(script, signature)
        for signature in (
            "  function _syncChrome(root) {",
            "  function _render(root) {",
            "  function _load(root) {",
        )
    )
    result = run_node_source(
        """
const SETTINGS_URL = "/settings", STYLES_KEY = "audio.tts_styles", DEFAULT_KEY = "audio.tts_style";
let ok = false;
const authFetch = () => Promise.resolve({ ok, json: () => Promise.resolve({ settings: [] }) });
const parseStyles = () => [], styleRows = () => [];
const _canEdit = () => true, setSafeHtml = () => {};
const drain = async () => { for (let i = 0; i < 4; i++) await new Promise(setImmediate); };
const toolbar = { hidden: false };
const root = {
  classList: { toggle() {} },
  querySelector: (sel) => (sel === "[data-vs-toolbar-actions]" ? toolbar : {}),
  _vs: { seq: 0, loadedOnce: false, styles: [], defaultName: "" },
};
"""
        + sliced
        + """
(async () => {
  const hidden = [];
  _syncChrome(root); hidden.push(toolbar.hidden);          // mounted, nothing loaded yet
  _load(root); await drain(); hidden.push(toolbar.hidden); // the load failed
  if (root._vs.loadedOnce) _render(root);                  // what a late permission answer does
  hidden.push(toolbar.hidden);
  ok = true;
  _load(root); await drain(); hidden.push(toolbar.hidden); // loaded
  ok = false;
  _load(root); await drain(); hidden.push(toolbar.hidden); // a reload failed: the page still has the list
  console.log(JSON.stringify(hidden));
})().catch((e) => { console.error(e); process.exit(1); });
"""
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [True, True, True, False, False]


# -- the contract the Voice page (voice.js) loads ---------------------------


def test_exposes_the_global_loader_and_its_read_only_gate() -> None:
    body = _JS.read_text(encoding="utf-8")
    assert "window.loadVoiceStyles = function (container) {" in body
    assert "window.TurnstoneVoiceStyles = {" in body
    assert 'hasPermission("admin.settings")' in body
    assert "window.voiceSettingsRefresh" in body
