"""Reading counts in Drossel: GSM reading sessions become Drossel pomodoro sessions.

Drossel (the owner's pomodoro app) syncs through a relay that keeps one envelope of records per
device and merges them (union, last-write-wins per id, deletions as tombstones). GSM publishes
its own envelope to the ``sessions`` collection, so every Drossel device sees each reading
session as a completed work session in the chosen category (default "JP Study"), named after
the game/anime/manga: EXP, streaks and dailies count reading without starting a timer.

* Ids are derived from the GSM session, so two PCs with the same synced history publish the same
  records, not doubles.
* Duration is GSM's own reading-time estimate (idle gaps not counted), as in GSM's stats.
* A session that overlaps a Drossel timer session in the same category is skipped: the timer
  already counted that time.
* Sessions that disappear (lines deleted) are published as tombstones; sessions older than the
  lookback are left as they are.

GSM also publishes one record per local calendar day to the ``facts`` collection (cards mined,
chars, reading time) so Drossel's plan can check its sentence-mining rule. A card counts on the
day of the line it was mined from, as in GSM's own stats.

The same envelope carries one heartbeat record (``gsm.alive``): the last local day GSM ran with
the bridge on. It is rewritten once per day, so Drossel can tell a stopped bridge from a day
with nothing to report.

The relay URL and secret are read from Drossel's settings on this PC; nothing secret is stored
in GSM's config.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

import requests

from GameSentenceMiner.util.config.configuration import get_config, logger

DROSSEL_SETTINGS = Path(os.environ.get("APPDATA", "")) / "Tomatenuhr von Flügel" / "data" / "settings.json"
DEFAULT_CATEGORY = "JP Study"
LEGACY_DEFAULT_CATEGORY = "JP Immersion"  # the default before the year plan's categories existed
LOOKBACK_SECONDS = 60 * 24 * 3600
MIN_SESSION_SECONDS = 120
OVERLAP_SHARE = 0.5
INTERVAL_SECONDS = 600
ID_PREFIX = "gsm-"
FACT_KIND = "gsm.day"
ALIVE_KIND = "gsm.alive"


def load_drossel_relay(path: Path = DROSSEL_SETTINGS) -> Optional[tuple[str, str]]:
    """(relay URL, secret) from Drossel's settings on this PC, or None when it has no relay."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    url = str(settings.get("syncUrl") or "").strip().rstrip("/")
    secret = str(settings.get("syncSecret") or "").strip()
    return (url, secret) if url.startswith("https://") and secret else None


def device_id(host: Optional[str] = None) -> str:
    name = re.sub(r"[^A-Za-z0-9-]", "-", host or socket.gethostname()).strip("-") or "pc"
    return f"gsm-{name}"[:64]


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def local_day(ts: float) -> str:
    """Local calendar day (midnight to midnight), as Drossel counts days."""
    return datetime.fromtimestamp(ts).date().isoformat()


def local_midnight(ts: float) -> float:
    return datetime.combine(datetime.fromtimestamp(ts).date(), datetime.min.time()).timestamp()


def fact_record_id(day: str, device: str) -> str:
    return f"{FACT_KIND}:{day}:{device}"


def alive_record_id(device: str) -> str:
    return f"{ALIVE_KIND}:{device}"


def build_alive_record(device: str, previous: Optional[dict], now: float) -> dict:
    """The heartbeat: one record per device, rewritten only when the local day changes."""
    day = local_day(now)
    if previous and previous.get("day") == day and not previous.get("deletedAt"):
        return previous
    stamp = iso(now)
    return {
        "id": alive_record_id(device),
        "kind": ALIVE_KIND,
        "day": day,
        "at": stamp,
        "device": device,
        "updatedAt": stamp,
        "deletedAt": None,
    }


def session_record_id(game_key: str, start_ts: float) -> str:
    return ID_PREFIX + hashlib.sha1(f"{game_key}|{int(start_ts)}".encode("utf-8")).hexdigest()[:24]


def category_id(envelopes: Iterable[dict], name: str) -> Optional[str]:
    """The live Drossel category with this name, after merging every device's copy."""
    merged: dict[str, dict] = {}
    for envelope in envelopes:
        for record in envelope.get("records") or []:
            if isinstance(record, dict) and record.get("id"):
                current = merged.get(record["id"])
                if current is None or str(record.get("updatedAt") or "") > str(current.get("updatedAt") or ""):
                    merged[record["id"]] = record
    wanted = name.strip().casefold()
    for record in merged.values():
        if (
            str(record.get("name") or "").strip().casefold() == wanted
            and not record.get("archived")
            and not record.get("deletedAt")
        ):
            return record["id"]
    return None


def _timer_intervals(envelopes: Iterable[dict], category: str) -> list[tuple[float, float]]:
    """Drossel's own work sessions in the category (not ours), as (start, end) epoch seconds."""
    intervals = []
    for envelope in envelopes:
        for record in envelope.get("records") or []:
            if (
                not isinstance(record, dict)
                or str(record.get("id", "")).startswith(ID_PREFIX)
                or record.get("deletedAt")
                or record.get("type") != "work"
                or record.get("categoryId") != category
            ):
                continue
            try:
                start = datetime.fromisoformat(str(record["startedAt"]).replace("Z", "+00:00")).timestamp()
                intervals.append((start, start + float(record.get("durationSec") or 0)))
            except (KeyError, ValueError):
                continue
    return intervals


def _overlaps_timer(start: float, end: float, intervals: list[tuple[float, float]]) -> bool:
    span = max(1.0, end - start)
    covered = sum(max(0.0, min(end, b) - max(start, a)) for a, b in intervals)
    return covered / span >= OVERLAP_SHARE


def _started_before(record: dict, ts: float) -> bool:
    try:
        return datetime.fromisoformat(str(record["startedAt"]).replace("Z", "+00:00")).timestamp() < ts
    except (KeyError, ValueError):
        return False


def build_records(
    sessions: Iterable[dict],
    category: str,
    previous: dict[str, dict],
    timer_intervals: list[tuple[float, float]],
    now_iso: str,
    window_start: float = 0.0,
) -> list[dict]:
    """Records to publish: current sessions plus tombstones for ones that are gone.

    ``sessions`` items: {game_key, title, start_ts, end_ts, seconds, lines, chars}.
    ``previous``: our last published records by id; unchanged records keep their updatedAt.
    Records that started before ``window_start`` are outside the lookback and kept as they are.
    """
    records: dict[str, dict] = {}
    for session in sessions:
        seconds = int(round(session["seconds"]))
        if seconds < MIN_SESSION_SECONDS or _overlaps_timer(session["start_ts"], session["end_ts"], timer_intervals):
            continue
        record = {
            "id": session_record_id(session["game_key"], session["start_ts"]),
            "categoryId": category,
            "subName": str(session["title"])[:80],
            "type": "work",
            "startedAt": iso(session["start_ts"]),
            "durationSec": seconds,
            "plannedSec": seconds,
            "completed": True,
            "note": f"GSM · {session['lines']} lines · {session['chars']} chars",
            "deletedAt": None,
        }
        old = previous.get(record["id"])
        unchanged = old is not None and {k: v for k, v in old.items() if k != "updatedAt"} == record
        record["updatedAt"] = old["updatedAt"] if unchanged else now_iso
        records[record["id"]] = record
    for record_id, old in previous.items():
        if record_id not in records:
            if old.get("deletedAt") or _started_before(old, window_start):
                records[record_id] = old
            else:
                records[record_id] = {**old, "deletedAt": now_iso, "updatedAt": now_iso}
    return sorted(records.values(), key=lambda r: r["id"])


def build_fact_records(
    days: dict[str, dict], device: str, previous: dict[str, dict], first_day: str, now_iso: str
) -> list[dict]:
    """Our ``gsm.day`` records: one per day with data, tombstones for days in the window without.

    ``days``: {day: {cardsMined, chars, readingSec}}. Days before ``first_day`` are outside the
    lookback and kept as they are.
    """
    records: dict[str, dict] = {}
    for day, facts in days.items():
        record = {
            "id": fact_record_id(day, device),
            "kind": FACT_KIND,
            "day": day,
            "device": device,
            "cardsMined": int(facts["cardsMined"]),
            "chars": int(facts["chars"]),
            "readingSec": round(facts["readingSec"]),
            "deletedAt": None,
        }
        old = previous.get(record["id"])
        unchanged = old is not None and {k: v for k, v in old.items() if k != "updatedAt"} == record
        record["updatedAt"] = old["updatedAt"] if unchanged else now_iso
        records[record["id"]] = record
    for record_id, old in previous.items():
        if record_id in records:
            continue
        if old.get("deletedAt") or str(old.get("day") or "") < first_day:
            records[record_id] = old
        else:
            records[record_id] = {**old, "deletedAt": now_iso, "updatedAt": now_iso}
    return sorted(records.values(), key=lambda r: r["id"])


def gsm_daily_facts(since: float) -> dict[str, dict]:
    """Cards mined, chars and reading time per local day for lines from ``since`` on.

    A card counts on its line's day, as in GSM's stats; reading time is GSM's estimate per game.
    """
    from GameSentenceMiner.util.database.db import GameLinesTable
    from GameSentenceMiner.web.stats import calculate_actual_reading_time
    from GameSentenceMiner.web.stats_api import _count_cards_from_raw_fields

    rows = GameLinesTable._db.fetchall(
        f"SELECT COALESCE(NULLIF(game_id, ''), game_name), timestamp, line_text, note_ids, "
        f"screenshot_in_anki, audio_in_anki FROM {GameLinesTable._table} WHERE timestamp >= ? ORDER BY timestamp",
        (since,),
    )
    days: dict[str, dict] = {}
    per_game: dict[tuple[str, str], list[tuple[float, str]]] = {}
    for game_key, ts, text, note_ids, screenshot, audio in rows:
        ts, text = float(ts), str(text or "")
        day = local_day(ts)
        facts = days.setdefault(day, {"cardsMined": 0, "chars": 0, "readingSec": 0.0})
        facts["cardsMined"] += _count_cards_from_raw_fields(note_ids, screenshot, audio)
        facts["chars"] += len(text)
        per_game.setdefault((day, str(game_key)), []).append((ts, text))
    for (day, _game), lines in per_game.items():
        days[day]["readingSec"] += calculate_actual_reading_time([t for t, _ in lines], [x for _, x in lines])
    return days


def gsm_reading_sessions(now: float, lookback: float = LOOKBACK_SECONDS) -> list[dict]:
    """Every GSM reading session that started within the lookback, with GSM's reading-time estimate."""
    from GameSentenceMiner.util import reading_sessions
    from GameSentenceMiner.util.database.db import GameLinesTable
    from GameSentenceMiner.web.stats import calculate_actual_reading_time

    games = GameLinesTable._db.fetchall(
        f"SELECT COALESCE(NULLIF(game_id, ''), game_name), game_name FROM {GameLinesTable._table} "
        f"WHERE timestamp >= ? GROUP BY COALESCE(NULLIF(game_id, ''), game_name)",
        (now - lookback,),
    )
    result = []
    for game_key, game_name in games:
        for session in reading_sessions.list_sessions(str(game_key), limit=100_000):
            if session.start_ts < now - lookback:
                continue
            lines = reading_sessions.get_session_lines(session.game_key, session.start_ts, session.end_ts)
            seconds = calculate_actual_reading_time(
                [float(ln.timestamp) for ln in lines], [str(ln.line_text or "") for ln in lines]
            )
            result.append(
                {
                    "game_key": session.game_key,
                    "title": session.game_name or str(game_name or ""),
                    "start_ts": session.start_ts,
                    "end_ts": session.end_ts,
                    "seconds": seconds,
                    "lines": session.line_count,
                    "chars": session.char_count,
                }
            )
    return result


class DrosselRelay:
    def __init__(self, url: str, secret: str, timeout: float = 20.0):
        self.url, self.secret, self.timeout = url.rstrip("/"), secret, timeout

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.secret}", "Content-Type": "application/json"}

    def envelopes(self, collection: str) -> list[dict]:
        response = requests.get(f"{self.url}/v1/{collection}", headers=self._headers(), timeout=self.timeout)
        response.raise_for_status()
        data = response.json()
        return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []

    def publish(self, collection: str, device: str, records: list[dict]) -> None:
        envelope = {"device": device, "savedAt": iso(time.time()), "records": records}
        response = requests.put(
            f"{self.url}/v1/{collection}/{device}", headers=self._headers(), json=envelope, timeout=self.timeout
        )
        response.raise_for_status()


def sync_once(
    relay: DrosselRelay,
    category_name: str,
    device: str,
    sessions_provider: Callable[[float], list[dict]] = gsm_reading_sessions,
    now: Optional[float] = None,
) -> dict:
    now = time.time() if now is None else now
    categories = relay.envelopes("categories")
    category = category_id(categories, category_name)
    if category is None and category_name.strip().casefold() == LEGACY_DEFAULT_CATEGORY.casefold():
        # A config still holding the old default, and no such category: use the plan's.
        category = category_id(categories, DEFAULT_CATEGORY)
    if category is None:
        return {"status": "error", "error": f'No Drossel category named "{category_name}".'}
    envelopes = relay.envelopes("sessions")
    previous = {
        r["id"]: r
        for e in envelopes
        if e.get("device") == device
        for r in e.get("records") or []
        if isinstance(r, dict) and str(r.get("id", "")).startswith(ID_PREFIX)
    }
    records = build_records(
        sessions_provider(now),
        category,
        previous,
        _timer_intervals(envelopes, category),
        iso(now),
        window_start=now - LOOKBACK_SECONDS,
    )
    changed = records != sorted(previous.values(), key=lambda r: r["id"])
    if changed:
        relay.publish("sessions", device, records)
    live = sum(1 for r in records if not r.get("deletedAt"))
    return {"status": "success", "published": changed, "sessions": live}


def sync_facts_once(
    relay: DrosselRelay,
    device: str,
    facts_provider: Optional[Callable[[float], dict[str, dict]]] = gsm_daily_facts,
    now: Optional[float] = None,
) -> dict:
    """Publish the day counts and the heartbeat. No provider: the day counts stay as they are."""
    now = time.time() if now is None else now
    since = local_midnight(now - LOOKBACK_SECONDS)
    mine = next((e for e in relay.envelopes("facts") if e.get("device") == device), {})
    ours, alive, foreign = {}, None, []
    for record in mine.get("records") or []:
        if isinstance(record, dict) and record.get("kind") == FACT_KIND and record.get("device") == device:
            ours[record["id"]] = record
        elif isinstance(record, dict) and record.get("id") == alive_record_id(device):
            alive = record
        else:
            foreign.append(record)
    before = sorted(ours.values(), key=lambda r: r["id"])
    records = (
        before
        if facts_provider is None
        else build_fact_records(facts_provider(since), device, ours, local_day(since), iso(now))
    )
    beat = build_alive_record(device, alive, now)
    changed = records != before or beat != alive
    if changed:
        relay.publish("facts", device, foreign + records + [beat])
    live = sum(1 for r in records if not r.get("deletedAt"))
    return {"status": "success", "published": changed, "days": live}


def _guarded(step: Callable[[], dict]) -> dict:
    try:
        return step()
    except requests.RequestException as exc:
        return {"status": "error", "error": f"Drossel relay: {exc.__class__.__name__}"}
    except Exception as exc:  # noqa: BLE001 - a bridge failure must never disturb GSM
        logger.exception("Drossel bridge failed")
        return {"status": "error", "error": str(exc)}


_thread: Optional[threading.Thread] = None
_last_result: dict = {"status": "never_ran"}


def last_result() -> dict:
    return dict(_last_result)


def run_now() -> dict:
    global _last_result
    advanced = get_config().advanced
    if not getattr(advanced, "drossel_reading_sync", False):
        _last_result = {"status": "disabled"}
        return last_result()
    relay = load_drossel_relay()
    if relay is None:
        _last_result = {"status": "error", "error": "Drossel has no relay set up on this PC."}
        return last_result()
    client, device = DrosselRelay(*relay), device_id()
    _last_result = _guarded(
        lambda: sync_once(client, str(getattr(advanced, "drossel_category", "") or DEFAULT_CATEGORY), device)
    )
    # With stats off no day counts go out, only the heartbeat.
    with_days = not getattr(advanced, "dont_collect_stats", False)
    facts = _guarded(lambda: sync_facts_once(client, device, gsm_daily_facts if with_days else None))
    if facts["status"] == "success":
        if with_days:
            _last_result["days"] = facts["days"]
    elif _last_result["status"] != "error":
        _last_result = {**facts, "sessions": _last_result.get("sessions", 0)}
    _last_result["at"] = time.time()
    if _last_result["status"] == "error":
        logger.warning(f"Drossel: {_last_result['error']}")
    return last_result()


def start_background_sync(interval: float = INTERVAL_SECONDS) -> None:
    """Publish every ``interval`` seconds while GSM runs (only does work when enabled)."""
    global _thread
    if _thread is not None:
        return

    def loop():
        while True:
            time.sleep(interval)
            run_now()

    _thread = threading.Thread(target=loop, name="drossel-bridge", daemon=True)
    _thread.start()
