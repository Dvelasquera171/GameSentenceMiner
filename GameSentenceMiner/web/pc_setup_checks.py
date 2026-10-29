"""Setup-check rows for a fresh PC: Anki, AnkiConnect add-on, Lapis/deck, Firefox add-ons, Luna, sync.

Everything here is read-only: files are only stat'ed or read, AnkiConnect calls only list names.
The PC setup wizard (electron-src/renderer/src/components/SetupWizard.tsx) shows these same rows.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path

from GameSentenceMiner.util.config.configuration import get_config, logger
from GameSentenceMiner.web.setup_check_api import (
    STATUS_FAIL,
    STATUS_OK,
    STATUS_SKIP,
    STATUS_WARN,
    AnkiCallError,
    Check,
    _anki_call,
    _format_age,
)

ANKICONNECT_ADDON_ID = "2055492159"
LAPIS_NOTE_TYPE = "Lapis"
MINING_DECK = "General Mining"
GSM_CONNECT_ID = "gsm-connect@gamesentenceminer"
# Yomitan's AMO id, and the id of its development builds.
YOMITAN_IDS = ("{6b733b82-9261-47ee-a595-2dda294a4d08}", "{2d13e145-294e-4ead-9bce-b4644b203a00}")
# Yomitan keeps dictionaries in IndexedDB; an imported JMdict-sized collection is far above this.
YOMITAN_DICTIONARY_MIN_BYTES = 10 * 1024 * 1024
RELAY_URL = "https://gsm-sync-relay.drossel-timer.workers.dev"
LUNA_WEBSOCKET_PORT = 2333
LUNA_STANDARD_CONFIG_PATH = Path(__file__).resolve().parents[1] / "assets" / "luna_standard_config.json"

WIZARD_FIX = "GSM → Set up this PC… walks through this step."


def _env(env: dict | None) -> dict:
    return os.environ if env is None else env


def _first_existing(paths) -> Path | None:
    for path in paths:
        if path and path.is_file():
            return path
    return None


def _env_paths(env: dict, *parts: tuple[str, str]) -> list[Path]:
    return [Path(env[var]) / rel for var, rel in parts if env.get(var)]


# ---------------------------------------------------------------------------
# Anki
# ---------------------------------------------------------------------------


def find_anki_exe(env: dict | None = None) -> Path | None:
    env = _env(env)
    return _first_existing(
        _env_paths(
            env,
            ("LOCALAPPDATA", "Programs/Anki/anki.exe"),
            ("ProgramFiles", "Anki/anki.exe"),
            ("ProgramFiles(x86)", "Anki/anki.exe"),
        )
    )


def anki_addons_dir(env: dict | None = None) -> Path | None:
    appdata = _env(env).get("APPDATA")
    return Path(appdata) / "Anki2" / "addons21" if appdata else None


def check_anki_installed(env: dict | None = None) -> Check:
    title = "Anki installed"
    exe = find_anki_exe(env)
    if exe:
        return Check("anki_installed", title, STATUS_OK, f"Found {exe}.")
    return Check(
        "anki_installed",
        title,
        STATUS_FAIL,
        "Anki was not found in its usual install folders.",
        "Install Anki from https://apps.ankiweb.net (or winget install Anki.Anki), then open it once. " + WIZARD_FIX,
    )


def check_ankiconnect_addon(env: dict | None = None) -> Check:
    title = "AnkiConnect add-on installed"
    addons = anki_addons_dir(env)
    folder = addons / ANKICONNECT_ADDON_ID if addons else None
    fix = f"In Anki: Tools → Add-ons → Get Add-ons… → code {ANKICONNECT_ADDON_ID} → OK, then close and reopen Anki."
    if not folder or not (folder / "__init__.py").is_file():
        return Check("ankiconnect_addon", title, STATUS_FAIL, f"No add-on folder {ANKICONNECT_ADDON_ID}.", fix)
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    if meta.get("disabled"):
        return Check(
            "ankiconnect_addon",
            title,
            STATUS_FAIL,
            "AnkiConnect is installed but disabled.",
            "In Anki: Tools → Add-ons → select AnkiConnect → Toggle Enabled, then restart Anki.",
        )
    return Check("ankiconnect_addon", title, STATUS_OK, f"Installed in {folder}.")


def check_lapis_and_deck(anki_call: Callable | None = None) -> list[Check]:
    """Read-only: the Lapis note type and the mining deck exist."""
    call = anki_call or _anki_call
    note_title, deck_title = f"Note type {LAPIS_NOTE_TYPE}", f"Deck '{MINING_DECK}'"
    try:
        models = list(call("modelNames") or [])
        decks = list(call("deckNames") or [])
    except AnkiCallError as exc:
        reason = f"AnkiConnect is not reachable: {exc}"
        return [
            Check("lapis_note_type", note_title, STATUS_SKIP, reason),
            Check("mining_deck", deck_title, STATUS_SKIP, reason),
        ]
    lapis = sorted(m for m in models if m.lower().startswith(LAPIS_NOTE_TYPE.lower()))
    if lapis:
        note = Check("lapis_note_type", note_title, STATUS_OK, f"Found {', '.join(lapis)}.")
    else:
        note = Check(
            "lapis_note_type",
            note_title,
            STATUS_FAIL,
            f"No {LAPIS_NOTE_TYPE} note type in Anki. Found: {', '.join(sorted(models)) or 'none'}.",
            "Sign in to AnkiWeb in Anki and press Sync to bring your collection from the other PC, or import a "
            "Lapis .apkg (File → Import). GSM does not change your Anki note types.",
        )
    if MINING_DECK in decks:
        deck = Check("mining_deck", deck_title, STATUS_OK, "Found.")
    else:
        deck = Check(
            "mining_deck",
            deck_title,
            STATUS_FAIL,
            f"Deck '{MINING_DECK}' not found. Found: {', '.join(sorted(decks)) or 'none'}.",
            f"Sync with AnkiWeb (Anki → Sync), or in Anki: Create Deck → '{MINING_DECK}'.",
        )
    return [note, deck]


# ---------------------------------------------------------------------------
# Firefox
# ---------------------------------------------------------------------------


def find_firefox_exe(env: dict | None = None) -> Path | None:
    env = _env(env)
    return _first_existing(
        _env_paths(
            env,
            ("ProgramFiles", "Mozilla Firefox/firefox.exe"),
            ("ProgramFiles(x86)", "Mozilla Firefox/firefox.exe"),
            ("LOCALAPPDATA", "Mozilla Firefox/firefox.exe"),
        )
    )


def firefox_profiles(env: dict | None = None) -> list[Path]:
    """Profile folders, the install's default profile first."""
    appdata = _env(env).get("APPDATA")
    if not appdata:
        return []
    root = Path(appdata) / "Mozilla" / "Firefox"
    ini = configparser.ConfigParser(interpolation=None)
    try:
        ini.read(root / "profiles.ini", encoding="utf-8")
    except (OSError, configparser.Error):
        return []

    def resolve(path: str, relative: bool) -> Path:
        return (root / path) if relative else Path(path)

    preferred: list[Path] = []
    others: list[Path] = []
    for section in ini.sections():
        data = ini[section]
        if section.startswith("Install") and data.get("Default"):
            preferred.append(resolve(data["Default"], True))
        elif section.startswith("Profile") and data.get("Path"):
            path = resolve(data["Path"], data.get("IsRelative", "1") == "1")
            (preferred if data.get("Default") == "1" else others).append(path)
    seen, result = set(), []
    for path in preferred + others:
        key = str(path).lower()
        if key not in seen and path.is_dir():
            seen.add(key)
            result.append(path)
    return result


def _profile_addons(profile: Path) -> dict[str, dict]:
    try:
        data = json.loads((profile / "extensions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {a.get("id"): a for a in data.get("addons") or [] if isinstance(a, dict)}


def _addon_state(addon: dict) -> str:
    if addon.get("userDisabled") or addon.get("appDisabled") or addon.get("softDisabled"):
        return "disabled"
    return "active" if addon.get("active", True) else "disabled"


def _find_addon(profiles: list[Path], ids) -> tuple[Path, dict] | None:
    found = None
    for profile in profiles:
        addons = _profile_addons(profile)
        for addon_id in ids:
            if addon_id in addons:
                if _addon_state(addons[addon_id]) == "active":
                    return profile, addons[addon_id]
                found = found or (profile, addons[addon_id])
    return found


def _addon_check(check_id: str, title: str, profiles: list[Path], ids, fix: str) -> Check:
    found = _find_addon(profiles, ids)
    if not found:
        return Check(check_id, title, STATUS_FAIL, "Not installed in any Firefox profile.", fix)
    profile, addon = found
    version = addon.get("version") or "?"
    if _addon_state(addon) != "active":
        return Check(
            check_id,
            title,
            STATUS_FAIL,
            f"Installed (v{version}) but disabled in profile {profile.name}.",
            "Firefox → ☰ → Add-ons and themes → Extensions: turn it on.",
        )
    return Check(check_id, title, STATUS_OK, f"v{version}, enabled in profile {profile.name}.")


def _extension_uuid(profile: Path, addon_ids) -> str | None:
    try:
        prefs = (profile / "prefs.js").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r'user_pref\("extensions\.webextensions\.uuids",\s*"((?:[^"\\]|\\.)*)"\);', prefs)
    if not match:
        return None
    try:
        uuids = json.loads(json.loads(f'"{match.group(1)}"'))
    except ValueError:
        return None
    for addon_id in addon_ids:
        if uuids.get(addon_id):
            return str(uuids[addon_id])
    return None


def _extension_idb_files(profile: Path, uuid: str) -> list[Path]:
    storage = profile / "storage" / "default"
    if not storage.is_dir():
        return []
    files = []
    for folder in storage.glob(f"moz-extension+++{uuid}*"):
        idb = folder / "idb"
        if idb.is_dir():
            files.extend(p for p in idb.iterdir() if p.is_file() and ".sqlite" in p.name)
    return files


def check_yomitan_data(profiles: list[Path]) -> list[Check]:
    """Dictionaries: size of Yomitan's IndexedDB. Settings: the mining deck name in its stored options."""
    dict_title, settings_title = "Yomitan dictionaries imported", "Yomitan settings imported"
    found = _find_addon(profiles, YOMITAN_IDS)
    uuid = _extension_uuid(found[0], YOMITAN_IDS) if found else None
    if not uuid:
        reason = "Yomitan is not installed in Firefox yet."
        return [
            Check("yomitan_dictionaries", dict_title, STATUS_SKIP, reason),
            Check("yomitan_settings", settings_title, STATUS_SKIP, reason),
        ]
    files = _extension_idb_files(found[0], uuid)
    size = sum(p.stat().st_size for p in files)
    import_fix = "Yomitan → Settings → Backup → Import Dictionary Collection: pick the .json file from GSM's yomitan_sync folder."
    if size >= YOMITAN_DICTIONARY_MIN_BYTES:
        dictionaries = Check(
            "yomitan_dictionaries", dict_title, STATUS_OK, f"Yomitan stores {size / 1048576:.0f} MB of data."
        )
    else:
        dictionaries = Check(
            "yomitan_dictionaries",
            dict_title,
            STATUS_FAIL,
            f"Yomitan stores only {size / 1048576:.1f} MB, so no dictionaries are imported yet.",
            import_fix,
        )
    needle = MINING_DECK.encode()
    seen = False
    for path in files:
        try:
            if needle in path.read_bytes():
                seen = True
                break
        except OSError:
            continue
    if seen:
        settings = Check("yomitan_settings", settings_title, STATUS_OK, f"Yomitan's options mention '{MINING_DECK}'.")
    else:
        settings = Check(
            "yomitan_settings",
            settings_title,
            STATUS_SKIP,
            f"Can't tell from Firefox's compressed storage. Mine one word with Yomitan: once a card lands in "
            f"'{MINING_DECK}', this row turns ok.",
            "Yomitan → Settings → Backup → Import Settings: pick the yomitan-settings .json file from GSM's "
            "yomitan_sync folder.",
        )
    return [dictionaries, settings]


def check_firefox(env: dict | None = None) -> list[Check]:
    exe = find_firefox_exe(env)
    profiles = firefox_profiles(env)
    if exe:
        installed = Check("firefox_installed", "Firefox installed", STATUS_OK, f"Found {exe}.")
    elif profiles:
        installed = Check("firefox_installed", "Firefox installed", STATUS_OK, "A Firefox profile exists.")
    else:
        installed = Check(
            "firefox_installed",
            "Firefox installed",
            STATUS_FAIL,
            "Firefox was not found.",
            "Install Firefox (winget install Mozilla.Firefox), open it once, then press Re-check. " + WIZARD_FIX,
        )
    if not profiles:
        reason = "No Firefox profile yet: open Firefox once."
        return [
            installed,
            Check("firefox_gsm_connect", "Firefox: GSM Connect add-on", STATUS_SKIP, reason),
            Check("firefox_yomitan", "Firefox: Yomitan add-on", STATUS_SKIP, reason),
            Check("yomitan_dictionaries", "Yomitan dictionaries imported", STATUS_SKIP, reason),
            Check("yomitan_settings", "Yomitan settings imported", STATUS_SKIP, reason),
        ]
    return [
        installed,
        _addon_check(
            "firefox_gsm_connect",
            "Firefox: GSM Connect add-on",
            profiles,
            (GSM_CONNECT_ID,),
            "GSM → Set up this PC… → Firefox → Install GSM Connect, then click Add in Firefox.",
        ),
        _addon_check(
            "firefox_yomitan",
            "Firefox: Yomitan add-on",
            profiles,
            YOMITAN_IDS,
            "Install Yomitan from https://addons.mozilla.org/firefox/addon/yomitan/ → Add to Firefox.",
        ),
        *check_yomitan_data(profiles),
    ]


# ---------------------------------------------------------------------------
# LunaTranslator
# ---------------------------------------------------------------------------


def _luna_exe_from_store() -> str:
    try:
        from GameSentenceMiner.util.config.electron_config import get_electron_store

        return str(get_electron_store().read_from_disk().get("lunaTranslatorPath") or "").strip()
    except Exception:  # noqa: BLE001 - the page must render without the Electron store
        return ""


def check_luna(luna_exe: str | None = None) -> list[Check]:
    title, config_title = "LunaTranslator installed", "LunaTranslator standard config"
    exe = Path(luna_exe if luna_exe is not None else _luna_exe_from_store())
    if not str(exe) or str(exe) == "." or not exe.is_file():
        return [
            Check(
                "luna_installed",
                title,
                STATUS_FAIL,
                "GSM has no LunaTranslator path, or the file is gone." if str(exe) not in ("", ".") else "Not set up.",
                WIZARD_FIX,
            ),
            Check("luna_config", config_title, STATUS_SKIP, "LunaTranslator is not set up."),
        ]
    installed = Check("luna_installed", title, STATUS_OK, f"{exe}")
    return [installed, check_luna_config(exe.parent)]


def luna_standard_config() -> dict:
    """The owner's standard Luna settings; Electron applies the same file (electron-src/main/ui/pc_setup.ts)."""
    return json.loads(LUNA_STANDARD_CONFIG_PATH.read_text(encoding="utf-8"))


def _subset_problems(actual, wanted, prefix: str = "") -> list[str]:
    problems = []
    for key, value in wanted.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            current = actual.get(key) if isinstance(actual, dict) else None
            problems.extend(_subset_problems(current if isinstance(current, dict) else {}, value, f"{name}."))
        elif not isinstance(actual, dict) or actual.get(key) != value:
            got = actual.get(key, "unset") if isinstance(actual, dict) else "unset"
            problems.append(f"{name} is {json.dumps(got)}, expected {json.dumps(value)}")
    return problems


def luna_config_problems(data: dict, standard: dict | None = None) -> list[str]:
    return _subset_problems(data, standard if standard is not None else luna_standard_config())


def check_luna_config(luna_dir: Path) -> Check:
    title = "LunaTranslator standard config"
    path = luna_dir / "userconfig" / "config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Check("luna_config", title, STATUS_FAIL, f"No {path} yet.", WIZARD_FIX)
    except (OSError, ValueError) as exc:
        return Check("luna_config", title, STATUS_FAIL, f"Cannot read {path}: {exc}", WIZARD_FIX)
    problems = luna_config_problems(data)
    if problems:
        return Check(
            "luna_config",
            title,
            STATUS_FAIL,
            "Differs from the standard: " + "; ".join(problems) + ".",
            "Close LunaTranslator, then GSM → Set up this PC… → LunaTranslator → Apply standard config.",
        )
    return Check("luna_config", title, STATUS_OK, f"Hooker only, WebSocket on port {LUNA_WEBSOCKET_PORT} ({path}).")


# ---------------------------------------------------------------------------
# Encrypted device sync
# ---------------------------------------------------------------------------


def check_device_sync(status: dict | None = None, now: float | None = None) -> Check:
    title = "Encrypted device sync"
    fix = (
        f"GSM Settings → Advanced → Encrypted device sync…: relay URL {RELAY_URL}, your access token and "
        "pairing key (from your password manager), enable it, then Sync now."
    )
    if status is None:
        try:
            from GameSentenceMiner.util.cloud_sync import cloud_sync_service

            status = cloud_sync_service.get_status()
        except Exception as exc:  # noqa: BLE001 - sync status must not break the page
            logger.debug("Setup check: sync status failed", exc_info=True)
            return Check("device_sync", title, STATUS_WARN, f"Could not read the sync status: {type(exc).__name__}.")
    if not status.get("configured"):
        reason = status.get("configuration_error") or "relay URL, access token or pairing key missing"
        return Check("device_sync", title, STATUS_FAIL, f"Not set up ({reason}).", fix)
    if not status.get("enabled"):
        return Check(
            "device_sync", title, STATUS_FAIL, "Set up but turned off.", "Tick Enable in Encrypted device sync."
        )
    last = status.get("last_result") or {}
    url = status.get("api_url") or ""
    if last.get("status") == "success":
        at = float(last.get("last_success_at") or last.get("finished_at") or 0)
        age = _format_age(max(0, int((now or time.time()) - at))) if at else "?"
        return Check("device_sync", title, STATUS_OK, f"Relay {url}; last sync {age} ago.")
    if last.get("status") == "error" or last.get("last_error"):
        return Check(
            "device_sync",
            title,
            STATUS_FAIL,
            f"Relay {url}; the last sync failed: {last.get('last_error') or last.get('reason') or 'error'}.",
            "Check the access token and pairing key, then Sync now.",
        )
    return Check(
        "device_sync",
        title,
        STATUS_WARN,
        f"Relay {url} is set up; no sync since GSM started.",
        "Settings → Advanced → Encrypted device sync… → Sync now.",
    )


def confirm_yomitan_settings_by_cards(checks: list[Check], anki_call: Callable | None = None) -> list[Check]:
    """A card Yomitan mined into the mining deck proves its settings were imported."""
    call = anki_call or _anki_call
    for index, check in enumerate(checks):
        if check.id != "yomitan_settings" or check.status == STATUS_OK:
            continue
        try:
            recent = call("findNotes", query=f'"deck:{MINING_DECK}" added:7') or []
        except AnkiCallError:
            continue
        if recent:
            checks[index] = Check(
                check.id,
                check.title,
                STATUS_OK,
                f"Confirmed: {len(recent)} card(s) mined into '{MINING_DECK}' in the last 7 days.",
            )
    return checks


def setup_checks() -> list[Check]:
    config = get_config()
    checks = [check_anki_installed(), check_ankiconnect_addon()]
    if config.anki.enabled:
        checks.extend(check_lapis_and_deck())
    checks.extend(confirm_yomitan_settings_by_cards(check_firefox()) if config.anki.enabled else check_firefox())
    checks.extend(check_luna())
    checks.append(check_device_sync())
    return checks
