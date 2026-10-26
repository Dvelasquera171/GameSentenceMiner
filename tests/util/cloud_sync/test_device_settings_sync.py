import copy
import json
import re
from pathlib import Path

import pytest

from GameSentenceMiner.util.cloud_sync import external_settings
from GameSentenceMiner.util.cloud_sync.settings import (
    GROUPS,
    HOTKEY_FIELDS,
    OVERLAY_FIELDS,
    apply_device_settings,
    apply_portable_settings,
    export_device_settings,
)
from GameSentenceMiner.util.cloud_sync.store import validate_record
from GameSentenceMiner.util.config.configuration import GSM_OWNED_OVERLAY_FIELDS, Hotkeys, ProfileConfig

REPO = Path(__file__).resolve().parents[3]
NEW_GROUPS = ["hotkeys", "overlay", "capture"]


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def pc_a(tmp_path):
    profile = ProfileConfig()
    profile.hotkeys.play_latest_audio = "num3"
    profile.hotkeys.pause_text_intake = "num9"
    profile.hotkeys.numpad_layout_applied = True
    profile.overlay.periodic = True
    profile.overlay.periodic_interval = 2.5
    profile.overlay.monitor_to_capture = 1
    profile.overlay.websocket_port = 9999
    profile.ai.api_key = "a-secret"
    electron = write(
        tmp_path / "a-electron.json",
        {
            "OCR": {"manualOcrHotkey": "num1", "areaSelectOcrHotkey": "num2", "ocr2": "oneocr", "scanRate": 1},
            "ocrNumpadHotkeysApplied": True,
            "textCaptureWizardEnabled": False,
            "runOverlayWithActiveGame": True,
            "lunaTranslatorPath": "C:/A/Luna",
            "ankiPath": "C:/A/anki.exe",
            "sceneLaunchProfiles": [
                {
                    "sceneId": "a-scene-1",
                    "sceneName": "Ever17",
                    "textHookMode": "luna",
                    "ocrMode": "none",
                    "launchOverlay": True,
                    "agentScriptPath": "C:/A/scripts/ever17.js",
                    "launchDelaySeconds": 2,
                    "gameExecutablePath": "C:/A/Ever17.exe",
                },
                {
                    "sceneId": "a-scene-2",
                    "sceneName": "Persona 5",
                    "textHookMode": "none",
                    "ocrMode": "manual",
                    "launchOverlay": True,
                    "agentScriptPath": "",
                    "launchDelaySeconds": 0,
                },
            ],
        },
    )
    overlay = write(
        tmp_path / "a-overlay.json",
        {
            "fontSize": 48,
            "toggleWindowHotkey": "num5",
            "sessionToggleHotkey": "num8",
            "showFurigana": True,
            "furiganaScale": 0.6,
            "gamepadJitenApiKey": "a-jiten-key",
            "gamepadServerPort": 55511,
            "weburl2": "ws://127.0.0.1:7275/ws/overlay",
            "numpadHotkeysApplied": True,
        },
    )
    return profile, electron, overlay


def pc_b(tmp_path):
    profile = ProfileConfig()
    profile.hotkeys.play_latest_audio = "f7"
    profile.hotkeys.numpad_layout_applied = False
    profile.overlay.monitor_to_capture = 0
    profile.overlay.websocket_port = 1234
    profile.ai.api_key = "b-secret"
    profile.paths.output_folder = "D:/B/output"
    electron = write(
        tmp_path / "b-electron.json",
        {
            "OCR": {"manualOcrHotkey": "Ctrl+Shift+G", "ocr2": "glens", "language": "ja"},
            "ocrNumpadHotkeysApplied": False,
            "lunaTranslatorPath": "E:/B/Luna",
            "ankiPath": "E:/B/anki.exe",
            "sceneLaunchProfiles": [
                {
                    "sceneId": "b-scene-1",
                    "sceneName": "Ever17",
                    "textHookMode": "agent",
                    "ocrMode": "none",
                    "launchOverlay": False,
                    "agentScriptPath": "E:/B/scripts/ever17.js",
                    "launchDelaySeconds": 0,
                    "gameExecutablePath": "E:/B/Ever17.exe",
                }
            ],
        },
    )
    overlay = write(
        tmp_path / "b-overlay.json",
        {
            "fontSize": 42,
            "gamepadJitenApiKey": "b-jiten-key",
            "gamepadServerPort": 55600,
            "weburl2": "ws://127.0.0.1:8000/ws/overlay",
            "numpadHotkeysApplied": False,
            "overlaySettingsProfilesEnabled": True,
            "overlayActiveProfileName": "Default",
            "overlayProfileSettings": {"Default": {"fontSize": 42}, "Other": {"fontSize": 30}},
        },
    )
    return profile, electron, overlay


def as_record(key, value):
    return {"kind": "setting", "id": key, "version": [1, "device-a"], "deleted": False, "data": value}


def test_round_trip_brings_choices_and_keeps_pc_b_paths_keys_and_ports(tmp_path):
    a_profile, a_electron, a_overlay = pc_a(tmp_path)
    b_profile, b_electron, b_overlay = pc_b(tmp_path)

    exported = export_device_settings(a_profile, NEW_GROUPS, a_electron, a_overlay)
    for key, value in exported.items():
        validate_record(json.loads(json.dumps(as_record(key, value))))
    assert not any("Path" in key or "Port" in key or "ApiKey" in key or "Url" in key for key in exported)
    assert "a-secret" not in json.dumps(exported) and "C:/A" not in json.dumps(exported)

    apply_device_settings(
        b_profile, json.loads(json.dumps(exported)), NEW_GROUPS, b_electron, b_overlay, notify_overlay=False
    )

    assert (b_profile.hotkeys.play_latest_audio, b_profile.hotkeys.pause_text_intake) == ("num3", "num9")
    assert b_profile.hotkeys.numpad_layout_applied is False
    assert (b_profile.overlay.periodic, b_profile.overlay.periodic_interval) == (True, 2.5)
    assert (b_profile.overlay.monitor_to_capture, b_profile.overlay.websocket_port) == (0, 1234)
    assert (b_profile.ai.api_key, b_profile.paths.output_folder) == ("b-secret", "D:/B/output")

    electron = read(b_electron)
    assert electron["OCR"]["manualOcrHotkey"] == "num1"
    assert electron["OCR"]["ocr2"] == "oneocr"
    assert electron["OCR"]["language"] == "ja"
    assert electron["ocrNumpadHotkeysApplied"] is False
    assert (electron["lunaTranslatorPath"], electron["ankiPath"]) == ("E:/B/Luna", "E:/B/anki.exe")
    assert (electron["textCaptureWizardEnabled"], electron["runOverlayWithActiveGame"]) == (False, True)
    ever17, persona = electron["sceneLaunchProfiles"]
    assert ever17 == {
        "sceneId": "b-scene-1",
        "sceneName": "Ever17",
        "textHookMode": "luna",
        "ocrMode": "none",
        "launchOverlay": True,
        "agentScriptPath": "E:/B/scripts/ever17.js",
        "launchDelaySeconds": 2,
        "gameExecutablePath": "E:/B/Ever17.exe",
    }
    assert persona["sceneName"] == "Persona 5" and persona["ocrMode"] == "manual"
    assert "sceneId" not in persona and persona["agentScriptPath"] == ""

    overlay = read(b_overlay)
    assert (overlay["fontSize"], overlay["showFurigana"], overlay["sessionToggleHotkey"]) == (48, True, "num8")
    assert overlay["overlayProfileSettings"]["Default"]["fontSize"] == 48
    assert overlay["overlayProfileSettings"]["Other"] == {"fontSize": 30}
    assert (overlay["gamepadJitenApiKey"], overlay["gamepadServerPort"]) == ("b-jiten-key", 55600)
    assert overlay["weburl2"] == "ws://127.0.0.1:8000/ws/overlay"
    assert overlay["numpadHotkeysApplied"] is False

    # Re-exporting on B gives the same values, so the two PCs do not ping-pong.
    assert export_device_settings(b_profile, NEW_GROUPS, b_electron, b_overlay) == exported


def test_missing_files_export_defaults_and_apply_creates_them(tmp_path):
    exported = export_device_settings(ProfileConfig(), NEW_GROUPS, tmp_path / "none.json", tmp_path / "none2.json")
    assert exported["electron.OCR.areaSelectOcrHotkey"] == "num2"
    assert exported["overlay_app.toggleWindowHotkey"] == "num5"
    assert exported["electron.sceneLaunchProfiles"] == []
    target = tmp_path / "new" / "settings.json"
    apply_device_settings(
        ProfileConfig(), {"overlay_app.fontSize": 50}, ["overlay"], overlay_path=target, notify_overlay=False
    )
    assert read(target) == {"fontSize": 50}


def test_only_selected_groups_export_and_apply(tmp_path):
    profile, electron, overlay = pc_a(tmp_path)
    exported = export_device_settings(profile, ["language"], electron, overlay)
    assert all(key.startswith("general.") for key in exported)
    with pytest.raises(ValueError, match="not enabled"):
        apply_device_settings(profile, {"overlay_app.fontSize": 50}, ["hotkeys"], electron, overlay, False)
    with pytest.raises(ValueError):
        apply_portable_settings(profile, {"overlay_app.fontSize": 50}, ["overlay"])


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("electron.lunaTranslatorPath", "C:/evil"),
        ("overlay_app.gamepadJitenApiKey", "stolen"),
        ("overlay_app.weburl2", "ws://evil"),
        ("overlay.websocket_port", 1),
        ("overlay.monitor_to_capture", 3),
        ("hotkeys.numpad_layout_applied", True),
        ("overlay_app.fontSize", "big"),
        ("overlay_app.fontSize", True),
        ("overlay_app.liveStatsFields", {"chars_per_hour": True}),
        ("electron.obsOcrScenes", [1]),
        ("electron.sceneLaunchProfiles", [{"sceneName": "x"}]),
        (
            "electron.sceneLaunchProfiles",
            [
                {
                    "sceneName": "x",
                    "textHookMode": "rootkit",
                    "ocrMode": "none",
                    "launchOverlay": False,
                    "launchDelaySeconds": 0,
                }
            ],
        ),
    ],
)
def test_per_pc_or_malformed_records_are_rejected_before_any_write(tmp_path, key, value):
    profile, electron, overlay = pc_b(tmp_path)
    before = (read(electron), read(overlay), copy.deepcopy(profile))
    with pytest.raises(ValueError):
        validate_record(as_record(key, value))
    with pytest.raises(ValueError):
        apply_device_settings(
            profile, {"overlay_app.fontSize": 60, key: value}, NEW_GROUPS, electron, overlay, notify_overlay=False
        )
    assert (read(electron), read(overlay), profile) == before


def test_integer_value_is_accepted_for_float_overlay_field():
    profile = ProfileConfig()
    apply_portable_settings(profile, {"overlay.periodic_interval": 2}, ["overlay"])
    assert profile.overlay.periodic_interval == 2


def test_allowlists_match_the_config_sources():
    assert set(HOTKEY_FIELDS) == {name for name in Hotkeys.__dataclass_fields__} - {"numpad_layout_applied"}
    assert set(OVERLAY_FIELDS) == set(GSM_OWNED_OVERLAY_FIELDS) - {"monitor_to_capture", "monitor_to_capture_id"}
    assert set(GROUPS) >= {"language", "anki", "text_processing", *NEW_GROUPS}
    store_ts = (REPO / "electron-src" / "main" / "store.ts").read_text(encoding="utf-8")
    for group in external_settings.ELECTRON_GROUPS.values():
        for path in group:
            assert re.search(rf"\b{re.escape(path.split('.')[-1])}\??:", store_ts), path
    main_js = (REPO / "GSM_Overlay" / "main.js").read_text(encoding="utf-8")
    defaults = main_js[
        main_js.index("const DEFAULT_USER_SETTINGS") : main_js.index("const CONFIGURED_HOTKEY_SETTING_KEYS")
    ]
    for group in external_settings.OVERLAY_APP_GROUPS.values():
        for key in group:
            assert f'"{key}":' in defaults, key
    overlay_sync = (REPO / "GSM_Overlay" / "synced_settings.js").read_text(encoding="utf-8")
    for key in ("gamepadJitenApiKey", "weburl2", "gamepadServerPort", "texthookerUrl"):
        assert f'"{key}"' in overlay_sync
