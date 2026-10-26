"""Explicit, opt-in preferences for the default profile; never whole config files."""

import copy
import dataclasses
import json
from functools import lru_cache

from GameSentenceMiner.util.cloud_sync import external_settings

LANGUAGE_FIELDS = ("native_language", "target_language")
ANKI_FIELDS = (
    "sentence",
    "sentence_audio",
    "picture",
    "word",
    "previous_sentence",
    "previous_image",
    "video",
    "sentence_furigana",
    "game_name",
)
TEXT_FIELDS = (
    "string_replacement",
    "processor_order",
    "remove_repeated_chars",
    "remove_repeated_chars_config",
    "remove_repeated_lines",
    "remove_repeated_lines_config",
    "remove_control_chars",
    "remove_non_japanese",
    "remove_newlines",
    "remove_numbers",
    "remove_english",
    "remove_curly_braces",
    "remove_angle_brackets",
    "extract_bracketed_text",
    "extract_lines",
    "extract_lines_config",
    "unicode_normalize",
    "unicode_normalize_config",
)
# numpad_layout_applied is a one-time local migration flag, so it stays per PC.
HOTKEY_FIELDS = (
    "open_utility",
    "play_latest_audio",
    "play_latest_audio_gamepad",
    "mute_target_window",
    "mute_target_window_gamepad",
    "unmute_target_window_on_focus",
    "manual_overlay_scan",
    "manual_overlay_scan_gamepad",
    "copy_game_screenshot",
    "copy_game_screenshot_gamepad",
    "process_pause",
    "process_pause_gamepad",
    "pause_text_intake",
    "pause_text_intake_gamepad",
    "relay_outputs_when_text_intake_paused",
)
# Monitor choice and websocket port depend on the PC.
OVERLAY_FIELDS = (
    "engine_v2",
    "periodic",
    "periodic_interval",
    "periodic_ratio",
    "scan_on_mouse_move",
    "scan_on_overlay_activation",
    "text_appears_instantly",
    "adaptive_ocr_retries",
    "base_scale",
    "inject_scanned_lines",
    "minimum_character_size",
    "use_overlay_area_config",
    "ocr_area_config_include_primary_areas",
    "ocr_area_config_include_secondary_areas",
    "ocr_area_config_use_exclusion_zones",
    "use_ocr_result_v2",
    "supplement_ocr_result_with_overlay",
    "last_sent_ocr_presence_check",
    "last_sent_ocr_presence_remove_notation",
    "last_sent_ocr_presence_invalidate_lookups",
    "check_previous_lines_for_recycled_indicator",
    "ocr_full_screen_instead_of_obs",
    "use_text_filtering",
    "manual_mode_desktop_background",
)
# Profile keys only; electron.* and overlay_app.* keys live in external_settings.
GROUPS = {
    "language": tuple(f"general.{name}" for name in LANGUAGE_FIELDS),
    "anki": tuple(f"anki.{name}" for name in ANKI_FIELDS),
    "text_processing": tuple(f"text_processing.{name}" for name in TEXT_FIELDS),
    "hotkeys": tuple(f"hotkeys.{name}" for name in HOTKEY_FIELDS),
    "overlay": tuple(f"overlay.{name}" for name in OVERLAY_FIELDS),
    "capture": (),
}


def _plain(value):
    return dataclasses.asdict(value) if dataclasses.is_dataclass(value) else copy.deepcopy(value)


def export_portable_settings(profile, groups):
    result = {}
    for group in groups:
        if group not in GROUPS:
            raise ValueError(f"Unknown settings sync group: {group}")
        for key in GROUPS[group]:
            section, name = key.split(".")
            value = _plain(getattr(getattr(profile, section), name))
            if section == "anki":
                value = {field: value[field] for field in ("name", "enabled", "overwrite", "append")}
            result[key] = value
    return result


def _validate_shape(value, template):
    if isinstance(template, dict):
        if not isinstance(value, dict) or set(value) != set(template):
            raise ValueError("Invalid synced settings fields.")
        for key in template:
            _validate_shape(value[key], template[key])
    elif isinstance(template, list):
        if not isinstance(value, list) or len(value) > 1000:
            raise ValueError("Invalid synced settings list.")
        for item in value:
            _validate_shape(item, template[0] if template else "")
    elif type(value) is not type(template) and not (type(template) is float and type(value) is int):
        raise ValueError("Invalid synced setting type.")
    elif isinstance(value, str) and len(value) > 20_000:
        raise ValueError("Synced setting is too long.")


@lru_cache(maxsize=1)
def _templates():
    from GameSentenceMiner.util.config.configuration import ProfileConfig

    templates = export_portable_settings(ProfileConfig(), GROUPS)
    templates["text_processing.string_replacement"]["rules"] = [
        {"enabled": True, "mode": "plain", "find": "", "replace": "", "case_sensitive": False, "whole_word": False}
    ]
    return templates


def validate_setting(key, value):
    if external_settings.is_external_key(key):
        if key not in external_settings.TEMPLATES:
            raise ValueError(f"Setting is not portable: {key}")
        external_settings.validate_external_setting(key, value)
        if len(json.dumps(value, ensure_ascii=False).encode("utf-8")) > 100_000:
            raise ValueError("Synced setting exceeds the size limit.")
        return
    templates = _templates()
    if key not in templates:
        raise ValueError(f"Setting is not portable: {key}")
    template = templates[key]
    _validate_shape(value, template)
    if len(json.dumps(value, ensure_ascii=False).encode("utf-8")) > 100_000:
        raise ValueError("Synced setting exceeds the size limit.")
    if key.endswith("unicode_normalize_config") and value["form"] not in {"NFC", "NFD", "NFKC", "NFKD"}:
        raise ValueError("Invalid Unicode normalization form.")
    if key.startswith("anki."):
        if key in {"anki.sentence", "anki.sentence_audio", "anki.picture", "anki.word"} and not value["enabled"]:
            raise ValueError("Core Anki fields must remain enabled.")
        if value["overwrite"] and value["append"]:
            raise ValueError("Anki fields cannot overwrite and append at the same time.")


def apply_portable_settings(profile, values, groups):
    allowed = {key for group in groups for key in GROUPS.get(group, ())}
    if any(external_settings.is_external_key(key) for key in values):
        raise ValueError("Use apply_device_settings for settings stored outside the GSM profile.")
    for key, value in values.items():
        if key not in allowed:
            raise ValueError(f"Setting is not enabled for sync: {key}")
        validate_setting(key, value)
    updated = copy.deepcopy(profile)
    for key, value in values.items():
        section, name = key.split(".")
        owner = getattr(updated, section)
        existing = getattr(owner, name)
        if dataclasses.is_dataclass(existing):
            merged = dataclasses.asdict(existing)
            merged.update(copy.deepcopy(value))
            value = type(existing).from_dict(merged)
        setattr(owner, name, copy.deepcopy(value))
    if any(key.startswith("anki.") for key in values):
        updated.anki.__post_init__()
    for section in {key.split(".")[0] for key in values}:
        setattr(profile, section, getattr(updated, section))


def preserve_synced_settings(baseline, edited, latest, groups):
    """Merge a background sync into an open editor without losing local edits."""
    before = export_portable_settings(baseline, groups)
    current = export_portable_settings(edited, groups)
    incoming = export_portable_settings(latest, groups)
    updates = {key: value for key, value in incoming.items() if current[key] == before[key] and value != current[key]}
    apply_portable_settings(edited, updates, groups)


def export_device_settings(profile, groups, electron_path=None, overlay_path=None):
    """Everything selected for sync on this PC: the profile keys plus the Electron and overlay app keys."""
    result = export_portable_settings(profile, groups)
    for group in groups:
        keys = external_settings.group_keys(group)
        result.update(
            external_settings.export_electron(
                [key for key in keys if key.startswith(external_settings.ELECTRON_PREFIX)], electron_path
            )
        )
        result.update(
            external_settings.export_overlay_app(
                [key for key in keys if key.startswith(external_settings.OVERLAY_APP_PREFIX)], overlay_path
            )
        )
    return result


def apply_device_settings(profile, values, groups, electron_path=None, overlay_path=None, notify_overlay=True):
    """Validate everything first, then write the profile, the Electron store and the overlay app settings."""
    allowed = {key for group in groups for key in (*GROUPS.get(group, ()), *external_settings.group_keys(group))}
    for key, value in values.items():
        if key not in allowed:
            raise ValueError(f"Setting is not enabled for sync: {key}")
        validate_setting(key, value)
    profile_values = {key: value for key, value in values.items() if not external_settings.is_external_key(key)}
    electron_values = {key: value for key, value in values.items() if key.startswith(external_settings.ELECTRON_PREFIX)}
    overlay_values = {
        key: value for key, value in values.items() if key.startswith(external_settings.OVERLAY_APP_PREFIX)
    }
    if profile_values:
        apply_portable_settings(profile, profile_values, groups)
    external_settings.apply_electron(electron_values, electron_path)
    external_settings.apply_overlay_app(overlay_values, overlay_path, notify=notify_overlay)
