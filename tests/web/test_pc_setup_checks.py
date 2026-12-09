from __future__ import annotations

import json
from pathlib import Path

import pytest

from GameSentenceMiner.web import pc_setup_checks as pc
from GameSentenceMiner.web.setup_check_api import AnkiCallError

YOMITAN_ID = pc.YOMITAN_IDS[0]


def _touch(path: Path, content: bytes | str = b"") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        path.write_text(content, encoding="utf-8")
    else:
        path.write_bytes(content)
    return path


@pytest.fixture
def env(tmp_path):
    return {
        "APPDATA": str(tmp_path / "Roaming"),
        "LOCALAPPDATA": str(tmp_path / "Local"),
        "ProgramFiles": str(tmp_path / "PF"),
    }


def _profile(env, addons: list[dict], uuids: dict | None = None) -> Path:
    root = Path(env["APPDATA"]) / "Mozilla" / "Firefox"
    _touch(
        root / "profiles.ini",
        "[Install308046B0AF4A39CB]\nDefault=Profiles/abc.default-release\nLocked=1\n\n"
        "[Profile0]\nName=default\nIsRelative=1\nPath=Profiles/old.default\n",
    )
    profile = root / "Profiles" / "abc.default-release"
    _touch(profile / "extensions.json", json.dumps({"addons": addons}))
    if uuids is not None:
        escaped = json.dumps(json.dumps(uuids))[1:-1]
        _touch(profile / "prefs.js", f'user_pref("extensions.webextensions.uuids", "{escaped}");\n')
    return profile


# --- Anki -----------------------------------------------------------------


def test_anki_installed_found_and_missing(env):
    assert pc.check_anki_installed(env).status == pc.STATUS_FAIL
    _touch(Path(env["LOCALAPPDATA"]) / "Programs" / "Anki" / "anki.exe")
    result = pc.check_anki_installed(env)
    assert result.status == pc.STATUS_OK
    assert "anki.exe" in result.detail


def test_ankiconnect_addon_states(env):
    folder = Path(env["APPDATA"]) / "Anki2" / "addons21" / pc.ANKICONNECT_ADDON_ID
    missing = pc.check_ankiconnect_addon(env)
    assert missing.status == pc.STATUS_FAIL
    assert pc.ANKICONNECT_ADDON_ID in missing.fix
    _touch(folder / "__init__.py", "")
    assert pc.check_ankiconnect_addon(env).status == pc.STATUS_OK
    _touch(folder / "meta.json", json.dumps({"disabled": True}))
    assert "disabled" in pc.check_ankiconnect_addon(env).detail


def _anki(models=("Lapis",), decks=("Default", "General Mining"), fail=False):
    calls = []

    def call(action, timeout=None, **params):
        calls.append(action)
        if fail:
            raise AnkiCallError("connection refused (is Anki running?)")
        return {"modelNames": list(models), "deckNames": list(decks)}[action]

    call.calls = calls
    return call


def test_lapis_and_deck_present_read_only():
    call = _anki()
    note, deck = pc.check_lapis_and_deck(call)
    assert (note.status, deck.status) == (pc.STATUS_OK, pc.STATUS_OK)
    assert set(call.calls) <= {"modelNames", "deckNames"}


def test_lapis_and_deck_missing():
    note, deck = pc.check_lapis_and_deck(_anki(models=("Basic",), decks=("Default",)))
    assert note.status == pc.STATUS_FAIL and "Basic" in note.detail
    assert deck.status == pc.STATUS_FAIL and "General Mining" in deck.detail


def test_lapis_and_deck_skip_when_anki_down():
    note, deck = pc.check_lapis_and_deck(_anki(fail=True))
    assert note.status == deck.status == pc.STATUS_SKIP


# --- Firefox --------------------------------------------------------------


def test_firefox_missing_entirely(env):
    checks = {c.id: c for c in pc.check_firefox(env)}
    assert checks["firefox_installed"].status == pc.STATUS_FAIL
    assert checks["firefox_gsm_connect"].status == pc.STATUS_SKIP
    assert checks["yomitan_dictionaries"].status == pc.STATUS_SKIP


def test_firefox_addons_installed_and_disabled(env):
    _touch(Path(env["ProgramFiles"]) / "Mozilla Firefox" / "firefox.exe")
    _profile(
        env,
        [
            {"id": pc.GSM_CONNECT_ID, "version": "0.1.0", "active": True},
            {"id": YOMITAN_ID, "version": "25.9.1", "active": False, "userDisabled": True},
        ],
    )
    checks = {c.id: c for c in pc.check_firefox(env)}
    assert checks["firefox_installed"].status == pc.STATUS_OK
    assert checks["firefox_gsm_connect"].status == pc.STATUS_OK
    assert "0.1.0" in checks["firefox_gsm_connect"].detail
    assert checks["firefox_yomitan"].status == pc.STATUS_FAIL
    assert "disabled" in checks["firefox_yomitan"].detail
    # No moz-extension uuid recorded yet: data checks wait.
    assert checks["yomitan_settings"].status == pc.STATUS_SKIP


def test_yomitan_data_imported(env):
    uuid = "1111-2222"
    profile = _profile(env, [{"id": YOMITAN_ID, "version": "25", "active": True}], {YOMITAN_ID: uuid})
    storage = profile / "storage" / "default"
    _touch(
        storage / f"moz-extension+++{uuid}" / "idb" / "123dict.sqlite", b"\0" * (pc.YOMITAN_DICTIONARY_MIN_BYTES + 1)
    )
    _touch(
        storage / f"moz-extension+++{uuid}^userContextId=4294967295" / "idb" / "9webExtensions-storage-local.sqlite",
        b"xx General Mining yy",
    )
    checks = {c.id: c for c in pc.check_yomitan_data(pc.firefox_profiles(env))}
    assert checks["yomitan_dictionaries"].status == pc.STATUS_OK
    assert checks["yomitan_settings"].status == pc.STATUS_OK


def test_yomitan_data_not_imported(env):
    uuid = "abcd"
    profile = _profile(env, [{"id": YOMITAN_ID, "active": True}], {YOMITAN_ID: uuid})
    _touch(profile / "storage" / "default" / f"moz-extension+++{uuid}" / "idb" / "1.sqlite", b"small")
    checks = {c.id: c for c in pc.check_yomitan_data(pc.firefox_profiles(env))}
    assert checks["yomitan_dictionaries"].status == pc.STATUS_FAIL
    assert "Import Dictionary Collection" in checks["yomitan_dictionaries"].fix
    assert checks["yomitan_settings"].status == pc.STATUS_SKIP
    assert "Mine one word" in checks["yomitan_settings"].detail


def test_firefox_profiles_prefers_install_default(env):
    _profile(env, [])
    old = Path(env["APPDATA"]) / "Mozilla" / "Firefox" / "Profiles" / "old.default"
    old.mkdir(parents=True)
    names = [p.name for p in pc.firefox_profiles(env)]
    assert names == ["abc.default-release", "old.default"]


# --- LunaTranslator -------------------------------------------------------


def test_luna_not_set_up():
    installed, config = pc.check_luna("")
    assert installed.status == pc.STATUS_FAIL
    assert config.status == pc.STATUS_SKIP


def test_luna_standard_config_ok_and_drift(tmp_path):
    exe = _touch(tmp_path / "Luna" / "LunaTranslator.exe")
    config_path = tmp_path / "Luna" / "userconfig" / "config.json"
    installed, config = pc.check_luna(str(exe))
    assert installed.status == pc.STATUS_OK
    assert config.status == pc.STATUS_FAIL and "No" in config.detail

    good = pc.luna_standard_config()
    good["fontsize"] = 18  # unrelated keys never matter
    _touch(config_path, json.dumps(good))
    assert pc.check_luna(str(exe))[1].status == pc.STATUS_OK

    drift = dict(good, networktcpport=1234)
    drift["sourcestatus2"] = dict(good["sourcestatus2"], ocr={"use": True})
    _touch(config_path, json.dumps(drift))
    result = pc.check_luna(str(exe))[1]
    assert result.status == pc.STATUS_FAIL
    assert "networktcpport is 1234, expected 2333" in result.detail
    assert "sourcestatus2.ocr.use" in result.detail


def test_luna_standard_is_hooker_only_websocket_2333():
    standard = pc.luna_standard_config()
    assert standard["sourcestatus2"]["texthook"]["use"] is True
    assert not any(v["use"] for k, v in standard["sourcestatus2"].items() if k != "texthook")
    assert standard["network_websocket"] == 1
    assert standard["networktcpport"] == pc.LUNA_WEBSOCKET_PORT == 2333


# --- Device sync ----------------------------------------------------------


def test_device_sync_states():
    assert pc.check_device_sync({"configured": False}).status == pc.STATUS_FAIL
    off = pc.check_device_sync({"configured": True, "enabled": False})
    assert off.status == pc.STATUS_FAIL and "turned off" in off.detail
    waiting = pc.check_device_sync({"configured": True, "enabled": True, "api_url": pc.RELAY_URL, "last_result": {}})
    assert waiting.status == pc.STATUS_WARN
    ok = pc.check_device_sync(
        {
            "configured": True,
            "enabled": True,
            "api_url": pc.RELAY_URL,
            "last_result": {"status": "success", "last_success_at": 1000.0},
        },
        now=1060.0,
    )
    assert ok.status == pc.STATUS_OK and "60 s" in ok.detail
    failed = pc.check_device_sync(
        {"configured": True, "enabled": True, "last_result": {"status": "error", "last_error": "401"}}
    )
    assert failed.status == pc.STATUS_FAIL and "401" in failed.detail


def test_device_sync_never_shows_secrets():
    status = {
        "configured": True,
        "enabled": True,
        "api_url": pc.RELAY_URL,
        "api_token": "SECRET-TOKEN",
        "sync_key": "SECRET-KEY",
        "last_result": {"status": "success", "last_success_at": 1.0},
    }
    result = pc.check_device_sync(status, now=2.0)
    text = json.dumps(result.__dict__)
    assert "SECRET" not in text


def test_setup_check_route_includes_pc_rows(monkeypatch):
    from flask import Flask

    from GameSentenceMiner.util import yomitan_sync
    from GameSentenceMiner.web import setup_check_api

    monkeypatch.setattr(yomitan_sync, "setup_checks", list)
    monkeypatch.setattr(pc, "setup_checks", lambda: [pc.Check("luna_installed", "Luna", pc.STATUS_OK)])
    captured = {}

    def fake_run_checks(run_ai_test=False, extra_checks=None, **_):
        captured["rows"] = [c.id for extra in extra_checks for c in extra()]
        return {"checks": [], "summary": {}}

    monkeypatch.setattr(setup_check_api, "run_checks", fake_run_checks)
    app = Flask(__name__)
    setup_check_api.register_setup_check_routes(app)
    assert app.test_client().get("/api/setup-check").status_code == 200
    assert captured["rows"] == ["luna_installed"]


def test_a_recent_card_in_the_mining_deck_confirms_the_yomitan_settings():
    unsure = pc.Check("yomitan_settings", "Yomitan settings imported", pc.STATUS_SKIP, "Can't tell.")
    other = pc.Check("firefox_yomitan", "Firefox: Yomitan add-on", pc.STATUS_OK, "v1")
    queries = []

    def anki(action, **params):
        queries.append((action, params))
        return [1, 2]

    checks = pc.confirm_yomitan_settings_by_cards([other, unsure], anki_call=anki)
    assert checks[0] is other
    assert checks[1].status == pc.STATUS_OK and "2 card(s)" in checks[1].detail
    assert queries == [("findNotes", {"query": '"deck:General Mining" added:7'})]


def test_yomitan_settings_stay_unsure_without_cards_or_anki():
    unsure = pc.Check("yomitan_settings", "Yomitan settings imported", pc.STATUS_SKIP, "Can't tell.")
    assert pc.confirm_yomitan_settings_by_cards([unsure], anki_call=lambda action, **p: [])[0].status == pc.STATUS_SKIP

    def offline(action, **params):
        raise AnkiCallError("down")

    assert pc.confirm_yomitan_settings_by_cards([unsure], anki_call=offline)[0].status == pc.STATUS_SKIP
