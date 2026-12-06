"""The Voice model role in the Models tab's remove guard.

``coordinator.voice_model_alias`` fails closed like the Coordinator role it sits beside: a
voice session whose role names a missing model cannot be created.  So the guard that refuses
to delete, disable or rename a model a routing setting names covers it, and has to say what
removing that model would stop.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from turnstone.console.server import _model_in_use_refusal

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from turnstone.core.storage._sqlite import SQLiteBackend

VOICE_ROLE = "coordinator.voice_model_alias"
STOPS_CREATES = "creates that rely on a setting naming a missing model fail."


@pytest.fixture(autouse=True)
def _no_host_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the guard off the developer's own config.toml, whose default it also reads."""
    import turnstone.core.config as _cfg

    monkeypatch.setattr(_cfg, "load_config", lambda section=None: {})


@pytest.fixture
def storage(tmp_path: Path, sqlite_backend_factory: Callable[..., SQLiteBackend]) -> SQLiteBackend:
    return sqlite_backend_factory(str(tmp_path / "models.db"))


def _name(storage: SQLiteBackend, key: str, alias: str) -> None:
    storage.upsert_system_setting(key=key, value=json.dumps(alias), node_id="")


@pytest.mark.parametrize("action", ["delete", "disable", "rename"])
def test_removing_the_model_the_voice_role_names_is_refused(
    storage: SQLiteBackend, action: str
) -> None:
    _name(storage, VOICE_ROLE, "gpt")

    refusal = _model_in_use_refusal(storage, "gpt", action)

    assert refusal is not None
    assert refusal.status_code == 409
    body = json.loads(bytes(refusal.body))
    assert body["code"] == "model_in_use"
    assert body["settings"] == [VOICE_ROLE]
    assert body["error"] == (
        f"'gpt' is still named by {VOICE_ROLE}. Point that setting at another model, or clear "
        f"it. Do this before you {action} it: {STOPS_CREATES}"
    )


def test_both_coordinator_roles_naming_a_model_give_the_clause_once(
    storage: SQLiteBackend,
) -> None:
    _name(storage, "coordinator.model_alias", "gpt")
    _name(storage, VOICE_ROLE, "gpt")

    refusal = _model_in_use_refusal(storage, "gpt", "delete")

    assert refusal is not None
    body = json.loads(bytes(refusal.body))
    assert body["settings"] == ["coordinator.model_alias", VOICE_ROLE]
    assert body["error"].endswith(f"Do this before you delete it: {STOPS_CREATES}")


def test_a_model_the_voice_role_does_not_name_is_not_held(storage: SQLiteBackend) -> None:
    _name(storage, VOICE_ROLE, "gpt")

    assert _model_in_use_refusal(storage, "spare", "delete") is None
