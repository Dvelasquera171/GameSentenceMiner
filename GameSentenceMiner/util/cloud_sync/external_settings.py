"""Portable settings stored outside the Python config: the Electron store and the overlay app.

Records use the ids ``electron.<path>`` and ``overlay_app.<key>``. Only allowlisted keys sync;
paths, ports, URLs, API keys, capture devices and one-time migration flags stay on each PC.
"""

import copy
import json
import math
import os

ELECTRON_PREFIX = "electron."
OVERLAY_APP_PREFIX = "overlay_app."

SCENE_TEXT_HOOK_MODES = ("none", "agent", "textractor", "luna")
SCENE_OCR_MODES = ("none", "auto", "manual")
SCENE_PROFILE_FIELDS = ("sceneName", "textHookMode", "ocrMode", "launchOverlay", "launchDelaySeconds")

# Mirrors electron-src/main/store.ts defaults (used when a key was never written).
ELECTRON_GROUPS = {
    "hotkeys": {
        "OCR.manualOcrHotkey": "num1",
        "OCR.manualOcrGamepad": "",
        "OCR.manualOcrDelayMs": 0,
        "OCR.manualOcrDelayGamepadOnly": False,
        "OCR.areaSelectOcrHotkey": "num2",
        "OCR.areaSelectOcrGamepad": "",
        "OCR.addAreaOcrHotkey": "Alt+Shift+N",
        "OCR.addAreaOcrGamepad": "",
        "OCR.wholeWindowOcrHotkey": "Ctrl+Shift+W",
        "OCR.wholeWindowOcrGamepad": "",
        "OCR.globalPauseHotkey": "Ctrl+Shift+P",
        "OCR.globalPauseGamepad": "",
        "windowTransparencyToolHotkey": "Ctrl+Alt+Y",
    },
    "capture": {
        "sceneLaunchProfiles": [],
        "textCaptureWizardEnabled": True,
        "runOverlayOnStartup": False,
        "runOverlayWithActiveGame": False,
        "startReadingSessionWithGame": True,
        "launchAnkiWithGame": True,
        "runManualOCROnStartup": False,
        "forceManualOcrAllProfiles": False,
        "ignoreActiveSceneForOcr": False,
        "obsOcrScenes": [],
        "launchAgentMinimized": False,
        "launchTextractorMinimized": False,
        "launchLunaTranslatorMinimized": False,
        "OCR.twoPassOCR": True,
        "OCR.optimize_second_scan": True,
        "OCR.ocr1": "meiki_text_detector",
        "OCR.ocr2": "glens",
        "OCR.scanRate": 0.5,
        "OCR.language": "ja",
        "OCR.advancedMode": False,
        "OCR.scanRate_basic": 0.5,
        "OCR.ocr1_advanced": "meiki_text_detector",
        "OCR.ocr2_advanced": "glens",
        "OCR.scanRate_advanced": 0.5,
        "OCR.keep_newline": False,
        "OCR.sendToClipboard": False,
    },
}

# Mirrors DEFAULT_USER_SETTINGS in GSM_Overlay/main.js.
OVERLAY_APP_GROUPS = {
    "hotkeys": {
        "showHotkey": "Shift + Space",
        "toggleFuriganaHotkey": "num7",
        "toggleWindowHotkey": "num5",
        "minimizeHotkey": "Alt+Shift+J",
        "yomitanSettingsHotkey": "nummult",
        "overlaySettingsHotkey": "numdiv",
        "translateHotkey": "num6",
        "liveStatsToggleHotkey": "numsub",
        "texthookerHotkey": "num4",
        "aiHelpHotkey": "num0",
        "sessionToggleHotkey": "num8",
        "gamepadKeyboardHotkey": "Alt+G",
        "gamepadKeyboardEnabled": True,
        "routeAllHotkeysThroughInputServer": False,
    },
    "overlay": {
        "fontSize": 42,
        "hideOverlayOnStartup": False,
        "hideOnStartup": True,
        "openSettingsOnStartup": False,
        "focusOverlayOnYomitanLookup": False,
        "manualMode": False,
        "manualModeType": "hold",
        "manualModeInactiveBehavior": "hide-overlay",
        "manualModeDisableInteractionFocusOverlay": False,
        "autoRequestTranslation": False,
        "showReadyIndicator": True,
        "showTextIndicators": True,
        "fadeTextIndicators": False,
        "showLiveStats": True,
        "showLiveGoals": True,
        "hideCompletedGoals": True,
        "hideLiveStatsOnTextOverlap": True,
        "liveStatsDisplayModeV2": "always",
        "liveStatsLayoutV2": "one-line",
        "liveStatsAutoHideSeconds": 5,
        "liveStatsPositionMode": "active-window",
        "liveStatsFields": {
            "chars_per_hour": True,
            "total_characters": True,
            "active_reading_time": True,
            "raw_reading_time": True,
            "cards_mined": True,
        },
        "pomodoroEnabled": False,
        "pomodoroWorkMinutes": 25,
        "pomodoroBreakMinutes": 5,
        "pomodoroAutoStart": False,
        "afkTimer": 5,
        "showFurigana": False,
        "readingLanguage": "japanese",
        "pinyinToneColors": True,
        "pinyinTone1Color": "#ff5252",
        "pinyinTone2Color": "#ffb300",
        "pinyinTone3Color": "#4caf50",
        "pinyinTone4Color": "#42a5f5",
        "pinyinTone5Color": "#e0e0e0",
        "hideFuriganaOnStartup": False,
        "furiganaScale": 0.55,
        "furiganaYOffset": -2,
        "furiganaColor": "#ffffff",
        "furiganaFontFamily": '"Yu Gothic UI", "Hiragino Sans", sans-serif',
        "furiganaFontWeight": "600",
        "furiganaOutlineColor": "#222222",
        "furiganaOutlineWidth": 1.5,
        "hideYomitanAfterMine": False,
        "jitenHighlightingEnabled": False,
        "jitenHighlightOpacity": 0.7,
        "jitenHighlightOffsetY": 3,
        "showJitenGradingButtons": False,
        "gamepadEnabled": True,
        "gamepadActivationMode": "modifier",
        "gamepadModifierButton": 4,
        "gamepadToggleButton": 8,
        "gamepadConfirmButton": 0,
        "gamepadCancelButton": 1,
        "gamepadForwardEnterButton": -1,
        "gamepadForwardSpaceButton": -1,
        "gamepadForwardCtrlButton": -1,
        "gamepadForwardEscapeButton": -1,
        "gamepadForwardClickButton": -1,
        "gamepadManualOverlayScanButton": -1,
        "gamepadTranslateButton": -1,
        "gamepadPauseToggleButton": -1,
        "gamepadTokenModeToggleButton": 3,
        "gamepadMineButton": 0,
        "gamepadNextEntryButton": 7,
        "gamepadPrevEntryButton": 6,
        "gamepadPrevJitenWordButton": -1,
        "gamepadNavigateUp": 12,
        "gamepadNavigateDown": 13,
        "gamepadNavigateLeft": 14,
        "gamepadNavigateRight": 15,
        "gamepadNextJitenWordButton": -1,
        "gamepadAutoConfirmSelection": True,
        "gamepadFocusOverlayOnEntry": True,
        "gamepadShowModeIndicator": True,
        "gamepadShowNavigationStatus": True,
        "gamepadRepeatDelay": 400,
        "gamepadRepeatRate": 150,
        "gamepadHoldNavigation": "repeat",
        "gamepadHorizontalWrap": "adjacent",
        "gamepadVerticalNavigation": "lines",
        "gamepadInitialPosition": "remember",
        "gamepadBlockJumpAnimation": False,
        "gamepadAnalogAcceleration": False,
        "gamepadControllerEnabled": True,
        "gamepadTokenMode": True,
        "gamepadTokenizerBackend": "sudachi",
        "gamepadLocalTokenizerFallbackBackend": "sudachi",
        "gamepadSudachiDictionary": "small",
        "gamepadYomitanScanLength": 10,
    },
}

TEMPLATES = {
    **{f"{ELECTRON_PREFIX}{path}": value for group in ELECTRON_GROUPS.values() for path, value in group.items()},
    **{f"{OVERLAY_APP_PREFIX}{key}": value for group in OVERLAY_APP_GROUPS.values() for key, value in group.items()},
}


def group_keys(group):
    return tuple(f"{ELECTRON_PREFIX}{path}" for path in ELECTRON_GROUPS.get(group, {})) + tuple(
        f"{OVERLAY_APP_PREFIX}{key}" for key in OVERLAY_APP_GROUPS.get(group, {})
    )


def is_external_key(key):
    return key.startswith((ELECTRON_PREFIX, OVERLAY_APP_PREFIX))


def _kind(value):
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    return type(value).__name__


def _validate_scene_profiles(value):
    if not isinstance(value, list) or len(value) > 1000:
        raise ValueError("Invalid synced game capture choices.")
    names = set()
    for profile in value:
        if not isinstance(profile, dict) or set(profile) != set(SCENE_PROFILE_FIELDS):
            raise ValueError("Invalid synced game capture choice.")
        name = profile["sceneName"]
        if not isinstance(name, str) or not name.strip() or len(name) > 512 or name in names:
            raise ValueError("Invalid synced game scene name.")
        names.add(name)
        if profile["textHookMode"] not in SCENE_TEXT_HOOK_MODES or profile["ocrMode"] not in SCENE_OCR_MODES:
            raise ValueError("Invalid synced game capture mode.")
        delay = profile["launchDelaySeconds"]
        if type(profile["launchOverlay"]) is not bool or _kind(delay) != "number" or not 0 <= delay <= 300:
            raise ValueError("Invalid synced game launch option.")


def validate_external_setting(key, value):
    template = TEMPLATES[key]
    if key == f"{ELECTRON_PREFIX}sceneLaunchProfiles":
        _validate_scene_profiles(value)
        return
    if _kind(value) != _kind(template):
        raise ValueError("Invalid synced setting type.")
    if _kind(value) == "number" and (not math.isfinite(value) or abs(value) > 1_000_000):
        raise ValueError("Invalid synced setting number.")
    if isinstance(value, str) and len(value) > 1000:
        raise ValueError("Synced setting is too long.")
    if isinstance(value, list) and (len(value) > 1000 or any(not isinstance(item, str) for item in value)):
        raise ValueError("Invalid synced setting list.")
    if isinstance(value, dict) and (
        set(value) != set(template) or any(type(item) is not bool for item in value.values())
    ):
        raise ValueError("Invalid synced setting fields.")


def _debug(message):
    from GameSentenceMiner.util.config.configuration import logger

    logger.debug(message)


# --- Electron store (electron/config.json) ---


def _electron_path():
    from GameSentenceMiner.util.config.electron_config import ELECTRON_CONFIG_PATH

    return ELECTRON_CONFIG_PATH


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path, data, indent):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.sync.tmp"
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=indent, ensure_ascii=False)
    os.replace(tmp_path, path)


def _get_path(data, path):
    current = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None, False
        current = current[part]
    return current, True


def _set_path(data, path, value):
    parts = path.split(".")
    current = data
    for part in parts[:-1]:
        if not isinstance(current.get(part), dict):
            current[part] = {}
        current = current[part]
    current[parts[-1]] = value


def _export_scene_profiles(value):
    result, names = [], set()
    for profile in value if isinstance(value, list) else []:
        if not isinstance(profile, dict):
            continue
        name = str(profile.get("sceneName") or "").strip()
        if not name or name in names:
            continue
        names.add(name)
        delay = profile.get("launchDelaySeconds")
        result.append(
            {
                "sceneName": name,
                "textHookMode": profile.get("textHookMode")
                if profile.get("textHookMode") in SCENE_TEXT_HOOK_MODES
                else "none",
                "ocrMode": profile.get("ocrMode") if profile.get("ocrMode") in SCENE_OCR_MODES else "none",
                "launchOverlay": profile.get("launchOverlay") is True,
                "launchDelaySeconds": delay
                if _kind(delay) == "number" and math.isfinite(delay) and 0 <= delay <= 300
                else 0,
            }
        )
    return result


def _apply_scene_profiles(existing, incoming):
    """Incoming choices replace the list; this PC keeps its scene ids, agent scripts and exe paths."""
    local = {
        str(profile.get("sceneName") or "").strip(): profile
        for profile in (existing if isinstance(existing, list) else [])
        if isinstance(profile, dict)
    }
    result = []
    for profile in incoming:
        merged = dict(local.get(profile["sceneName"], {"agentScriptPath": ""}))
        merged.update(copy.deepcopy(profile))
        result.append(merged)
    return result


def export_electron(keys, path=None):
    if not keys:
        return {}
    data = _read_json(path or _electron_path())
    result = {}
    for key in keys:
        store_path = key[len(ELECTRON_PREFIX) :]
        value, found = _get_path(data, store_path)
        if store_path == "sceneLaunchProfiles":
            value = _export_scene_profiles(value)
        elif not found or _kind(value) != _kind(TEMPLATES[key]):
            value = copy.deepcopy(TEMPLATES[key])
        result[key] = value
    return result


def apply_electron(values, path=None):
    if not values:
        return
    path = path or _electron_path()
    data = _read_json(path)
    for key, value in values.items():
        store_path = key[len(ELECTRON_PREFIX) :]
        if store_path == "sceneLaunchProfiles":
            value = _apply_scene_profiles(_get_path(data, store_path)[0], value)
        _set_path(data, store_path, copy.deepcopy(value))
    _write_json(path, data, indent=4)
    try:
        from GameSentenceMiner.util.config.electron_config import reload_electron_config

        reload_electron_config()
    except Exception as exc:  # noqa: BLE001
        _debug(f"Could not reload the Electron settings after sync: {exc}")


# --- Overlay app (gsm_overlay/settings.json) ---


def overlay_settings_path():
    base = os.environ.get("GSM_OVERLAY_DATA_PATH") or (
        os.path.join(os.environ["APPDATA"], "gsm_overlay")
        if os.environ.get("APPDATA")
        else os.path.join(os.path.expanduser("~"), ".config", "gsm_overlay")
    )
    return os.path.join(base, "settings.json")


def export_overlay_app(keys, path=None):
    if not keys:
        return {}
    data = _read_json(path or overlay_settings_path())
    result = {}
    for key in keys:
        name = key[len(OVERLAY_APP_PREFIX) :]
        value = data.get(name)
        try:
            validate_external_setting(key, value)
        except ValueError:
            value = copy.deepcopy(TEMPLATES[key])
        result[key] = value
    return result


def apply_overlay_app(values, path=None, notify=True):
    if not values:
        return
    path = path or overlay_settings_path()
    data = _read_json(path)
    settings = {key[len(OVERLAY_APP_PREFIX) :]: copy.deepcopy(value) for key, value in values.items()}
    data.update(settings)
    # With overlay profiles on, the active profile's copy wins when the overlay starts.
    profiles = data.get("overlayProfileSettings")
    active = data.get("overlayActiveProfileName")
    if (
        data.get("overlaySettingsProfilesEnabled") is True
        and isinstance(profiles, dict)
        and isinstance(profiles.get(active), dict)
    ):
        profiles[active].update(copy.deepcopy(settings))
    _write_json(path, data, indent=2)
    if notify:
        _notify_overlay(settings)


def _notify_overlay(settings):
    """A running overlay keeps settings in memory, so hand it the change to apply and save."""
    try:
        from GameSentenceMiner.web.gsm_websocket import ID_OVERLAY, websocket_manager

        if websocket_manager.has_clients(ID_OVERLAY):
            websocket_manager.send_nowait(ID_OVERLAY, {"type": "gsm-synced-overlay-settings", "settings": settings})
    except Exception as exc:  # noqa: BLE001
        _debug(f"Could not hand synced settings to the overlay: {exc}")
