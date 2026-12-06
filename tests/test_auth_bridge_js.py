"""Modules both panes import reach auth through the page's one auth.js instance.

The interactive pane's host imports ``./auth.js``.  The standalone coordinator
page loads auth.js by a version-stamped tag, and to the browser a module URL
with a different query is a second instance: the same storage, its own change
listeners.  So a module both panes import cannot import ``./auth.js`` itself;
it imports ``auth_bridge.js``, which forwards to the instance the page loaded.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from tests._js_harness_helpers import demodulize, node_skip, run_node_source, strip_js_comments

pytestmark = node_skip

_SHARED = Path(__file__).resolve().parents[1] / "turnstone" / "shared_static"
_BRIDGE = _SHARED / "auth_bridge.js"


def _run(body: str) -> Any:
    source = "globalThis.window = {};\n" + demodulize(_BRIDGE) + f"\n{body}\n"
    result = run_node_source(source)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_each_call_reaches_the_instance_the_page_has_then() -> None:
    # window is read at the call, not when the bridge is evaluated: the bridge
    # may be imported before the page's auth.js has run.
    out = _run(
        """
window.authFetch = (url, init) => ["first", url, init.method];
window.authGeneration = () => 1;
const a = [authFetch("/x", { method: "POST" }), authGeneration()];
window.authFetch = (url) => ["second", url];
window.authGeneration = () => 2;
const b = [authFetch("/y"), authGeneration()];
console.log(JSON.stringify({ a, b }));
"""
    )
    assert out == {"a": [["first", "/x", "POST"], 1], "b": [["second", "/y"], 2]}


def test_the_bridge_itself_imports_nothing() -> None:
    code = strip_js_comments(_BRIDGE.read_text(encoding="utf-8"))
    assert not re.search(r"^\s*import\b", code, flags=re.M)
