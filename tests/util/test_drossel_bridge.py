from __future__ import annotations

import json
from types import SimpleNamespace

from GameSentenceMiner.util import drossel_bridge as db

NOW = 1_791_500_000.0
NOW_ISO = db.iso(NOW)
JP = "20fb612a-7f72-4faa-a762-e698eb3f58c4"


def session(start, seconds=1500, title="Azumanga Daioh", key="c1ede634"):
    return {
        "game_key": key,
        "title": title,
        "start_ts": start,
        "end_ts": start + seconds + 60,
        "seconds": seconds,
        "lines": 120,
        "chars": 2400,
    }


def test_relay_settings_come_from_drossel(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"syncUrl": "https://tomatenuhr-sync.example.workers.dev/", "syncSecret": "s3cret"}),
        encoding="utf-8",
    )
    assert db.load_drossel_relay(path) == ("https://tomatenuhr-sync.example.workers.dev", "s3cret")
    path.write_text(json.dumps({"syncUrl": "", "syncSecret": ""}), encoding="utf-8")
    assert db.load_drossel_relay(path) is None
    assert db.load_drossel_relay(tmp_path / "missing.json") is None


def test_device_id_fits_the_relay_rules():
    assert db.device_id("DESKTOP_1 (main)") == "gsm-DESKTOP-1--main"
    assert len(db.device_id("x" * 200)) == 64


def test_category_is_found_by_name_after_merging_devices():
    envelopes = [
        {"device": "a", "records": [{"id": JP, "name": "JP Immersion", "archived": False, "updatedAt": "2026-08-01"}]},
        {
            "device": "b",
            "records": [{"id": "old", "name": "JP Immersion", "archived": True, "updatedAt": "2026-08-02"}],
        },
    ]
    assert db.category_id(envelopes, " jp immersion ") == JP
    assert db.category_id(envelopes, "Piano") is None


def test_records_are_completed_work_sessions_named_after_the_title():
    [record] = db.build_records([session(NOW - 3600)], JP, {}, [], NOW_ISO)
    assert record == {
        "id": db.session_record_id("c1ede634", NOW - 3600),
        "categoryId": JP,
        "subName": "Azumanga Daioh",
        "type": "work",
        "startedAt": db.iso(NOW - 3600),
        "durationSec": 1500,
        "plannedSec": 1500,
        "completed": True,
        "note": "GSM · 120 lines · 2400 chars",
        "deletedAt": None,
        "updatedAt": NOW_ISO,
    }


def test_short_sessions_and_time_a_drossel_timer_covered_are_skipped():
    timer = [(NOW - 3700, NOW - 3700 + 1500)]
    records = db.build_records(
        [session(NOW - 3600), session(NOW - 9000, seconds=60), session(NOW - 20000)], JP, {}, timer, NOW_ISO
    )
    assert [r["startedAt"] for r in records] == [db.iso(NOW - 20000)]


def test_unchanged_records_keep_their_stamp_and_gone_ones_become_tombstones():
    first = db.build_records([session(NOW - 3600), session(NOW - 20000)], JP, {}, [], "2026-10-01T00:00:00.000Z")
    previous = {r["id"]: r for r in first}
    later = db.build_records([session(NOW - 3600)], JP, previous, [], NOW_ISO)
    kept = next(r for r in later if r["startedAt"] == db.iso(NOW - 3600))
    gone = next(r for r in later if r["startedAt"] == db.iso(NOW - 20000))
    assert kept["updatedAt"] == "2026-10-01T00:00:00.000Z" and kept["deletedAt"] is None
    assert gone["deletedAt"] == NOW_ISO and gone["updatedAt"] == NOW_ISO

    # A session that grew while reading gets a fresh stamp.
    grown = db.build_records([session(NOW - 3600, seconds=1800)], JP, previous, [], NOW_ISO)
    assert next(r for r in grown if not r["deletedAt"])["updatedAt"] == NOW_ISO


def test_sessions_older_than_the_lookback_are_left_as_they_are():
    stamp = "2026-10-01T00:00:00.000Z"
    window = NOW - db.LOOKBACK_SECONDS
    old_start, gone_start = window - 86400, NOW - 20000
    published = db.build_records([session(old_start), session(gone_start), session(NOW - 3600)], JP, {}, [], stamp)
    tomb = {**published[0], "id": "gsm-oldtomb", "startedAt": db.iso(old_start - 86400), "deletedAt": stamp}
    previous = {r["id"]: r for r in published + [tomb]}

    # The provider no longer returns the old session (outside the lookback) nor the vanished one.
    later = db.build_records([session(NOW - 3600)], JP, previous, [], NOW_ISO, window_start=window)
    by_start = {r["startedAt"]: r for r in later if r["id"] != "gsm-oldtomb"}
    old = by_start[db.iso(old_start)]
    assert old == previous[old["id"]] and old["deletedAt"] is None and old["updatedAt"] == stamp
    assert by_start[db.iso(gone_start)]["deletedAt"] == NOW_ISO
    assert by_start[db.iso(NOW - 3600)]["updatedAt"] == stamp
    assert next(r for r in later if r["id"] == "gsm-oldtomb") == tomb


def test_sync_keeps_old_sessions_out_of_the_lookback():
    relay = FakeRelay([{"device": "phone", "records": [{"id": JP, "name": "JP Immersion"}]}], [])
    start = NOW - 3600
    db.sync_once(relay, "JP Immersion", "gsm-desk", lambda now: [session(start)], now=NOW)
    # 61 days later the provider's lookback no longer includes it.
    later = NOW + db.LOOKBACK_SECONDS + 86400
    result = db.sync_once(relay, "JP Immersion", "gsm-desk", lambda now: [], now=later)
    assert result == {"status": "success", "published": False, "sessions": 1}
    assert len(relay.published) == 1


class FakeRelay:
    def __init__(self, categories, sessions):
        self.collections = {"categories": categories, "sessions": sessions}
        self.published = []

    def envelopes(self, collection):
        return self.collections[collection]

    def publish(self, collection, device, records):
        self.published.append((collection, device, records))
        envelope = {"device": device, "records": records}
        self.collections[collection] = [e for e in self.collections[collection] if e["device"] != device] + [envelope]


def test_sync_publishes_only_when_something_changed():
    relay = FakeRelay([{"device": "phone", "records": [{"id": JP, "name": "JP Immersion"}]}], [])
    provider = lambda now: [session(NOW - 3600)]  # noqa: E731

    first = db.sync_once(relay, "JP Immersion", "gsm-desk", provider, now=NOW)
    assert first == {"status": "success", "published": True, "sessions": 1}
    second = db.sync_once(relay, "JP Immersion", "gsm-desk", provider, now=NOW + 600)
    assert second["published"] is False
    assert len(relay.published) == 1 and relay.published[0][1] == "gsm-desk"


def test_sync_reports_a_missing_category():
    relay = FakeRelay([], [])
    result = db.sync_once(relay, "JP Immersion", "gsm-desk", lambda now: [], now=NOW)
    assert result["status"] == "error" and "JP Immersion" in result["error"]


def test_the_old_default_category_falls_back_to_the_plans():
    relay = FakeRelay([{"device": "phone", "records": [{"id": JP, "name": "JP Study"}]}], [])
    result = db.sync_once(relay, "JP Immersion", "gsm-desk", lambda now: [session(NOW - 3600)], now=NOW)
    assert result["status"] == "success" and relay.published[0][2][0]["categoryId"] == JP
    # Only the old default falls back; any other missing name is still an error.
    assert db.sync_once(relay, "Reading", "gsm-desk", lambda now: [], now=NOW)["status"] == "error"

    # A real "JP Immersion" category still wins over the fallback.
    own = "11111111-2222-4333-8444-555555555555"
    both = FakeRelay(
        [{"device": "phone", "records": [{"id": JP, "name": "JP Study"}, {"id": own, "name": "JP Immersion"}]}], []
    )
    db.sync_once(both, "JP Immersion", "gsm-desk", lambda now: [session(NOW - 3600)], now=NOW)
    assert both.published[0][2][0]["categoryId"] == own
    assert db.DEFAULT_CATEGORY == "JP Study"


def test_run_now_is_off_until_enabled(monkeypatch):
    monkeypatch.setattr(db, "get_config", lambda: SimpleNamespace(advanced=SimpleNamespace(drossel_reading_sync=False)))
    assert db.run_now()["status"] == "disabled"


def test_gsm_sessions_use_gsms_reading_time_and_skip_old_ones(monkeypatch):
    from GameSentenceMiner.util import reading_sessions
    from GameSentenceMiner.util.database.db import GameLinesTable
    from GameSentenceMiner.web import stats

    recent = SimpleNamespace(
        game_key="g1", game_name="Azumanga Daioh", start_ts=NOW - 3600, end_ts=NOW - 1800, line_count=2, char_count=10
    )
    old = SimpleNamespace(
        game_key="g1",
        game_name="Azumanga Daioh",
        start_ts=NOW - 90 * 86400,
        end_ts=NOW - 90 * 86400 + 60,
        line_count=1,
        char_count=3,
    )
    lines = [
        SimpleNamespace(timestamp=NOW - 3600, line_text="一行目"),
        SimpleNamespace(timestamp=NOW - 1800, line_text="二行目"),
    ]
    monkeypatch.setattr(GameLinesTable._db, "fetchall", lambda *_a, **_k: [("g1", "Azumanga Daioh")])
    monkeypatch.setattr(reading_sessions, "list_sessions", lambda key, limit: [recent, old])
    monkeypatch.setattr(reading_sessions, "get_session_lines", lambda key, start, end: lines)
    monkeypatch.setattr(stats, "calculate_actual_reading_time", lambda ts, texts: 900.0)

    assert db.gsm_reading_sessions(NOW) == [
        {
            "game_key": "g1",
            "title": "Azumanga Daioh",
            "start_ts": NOW - 3600,
            "end_ts": NOW - 1800,
            "seconds": 900.0,
            "lines": 2,
            "chars": 10,
        }
    ]


# --- Daily facts (cards mined per day) ---

DAY = db.local_day(NOW)
NOON = db.local_midnight(NOW) + 12 * 3600  # the heartbeat changes at local midnight; stay clear of it


def day_facts(cards=4, chars=9800, seconds=3600.4):
    return {"cardsMined": cards, "chars": chars, "readingSec": seconds}


def test_local_day_is_the_calendar_day_not_the_stats_rollover(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    import time as _time

    if hasattr(_time, "tzset"):
        _time.tzset()
        # 00:30 local belongs to the new calendar day even if GSM's stats roll over later.
        ts = db.datetime(2026, 12, 14, 0, 30).timestamp()
        assert db.local_day(ts) == "2026-12-14"
        assert db.local_midnight(ts) == db.datetime(2026, 12, 14).timestamp()
    monkeypatch.delenv("TZ")
    if hasattr(_time, "tzset"):
        _time.tzset()


def test_fact_record_shape():
    [record] = db.build_fact_records({"2026-12-14": day_facts()}, "gsm-MYPC", {}, "2026-10-15", NOW_ISO)
    assert record == {
        "id": "gsm.day:2026-12-14:gsm-MYPC",
        "kind": "gsm.day",
        "day": "2026-12-14",
        "device": "gsm-MYPC",
        "cardsMined": 4,
        "chars": 9800,
        "readingSec": 3600,
        "updatedAt": NOW_ISO,
        "deletedAt": None,
    }


def test_fact_stamps_tombstones_and_days_outside_the_window():
    stamp = "2026-10-01T00:00:00.000Z"
    first = db.build_fact_records(
        {"2026-12-13": day_facts(), "2026-12-14": day_facts(cards=1)}, "gsm-a", {}, "2026-10-15", stamp
    )
    old = {**first[0], "id": "gsm.day:2026-09-01:gsm-a", "day": "2026-09-01"}
    previous = {r["id"]: r for r in first + [old]}

    # Unchanged day keeps its stamp; a changed count bumps it; a day with no data is a tombstone.
    later = db.build_fact_records({"2026-12-14": day_facts(cards=2)}, "gsm-a", previous, "2026-10-15", NOW_ISO)
    by_day = {r["day"]: r for r in later}
    assert by_day["2026-12-14"]["updatedAt"] == NOW_ISO and by_day["2026-12-14"]["cardsMined"] == 2
    assert by_day["2026-12-13"]["deletedAt"] == NOW_ISO and by_day["2026-12-13"]["updatedAt"] == NOW_ISO
    # Older than the lookback: left exactly as it was, not tombstoned.
    assert by_day["2026-09-01"] == old

    same = db.build_fact_records(
        {"2026-12-13": day_facts(), "2026-12-14": day_facts(cards=1)}, "gsm-a", previous, "2026-10-15", NOW_ISO
    )
    assert {r["day"]: r["updatedAt"] for r in same if r["day"] != "2026-09-01"} == {
        "2026-12-13": stamp,
        "2026-12-14": stamp,
    }

    # A tombstone stays as it is; it is revived if the day gets data again.
    tomb = {r["id"]: r for r in later}
    again = db.build_fact_records({}, "gsm-a", tomb, "2026-10-15", "2026-12-20T00:00:00.000Z")
    assert next(r for r in again if r["day"] == "2026-12-13") == tomb["gsm.day:2026-12-13:gsm-a"]
    revived = db.build_fact_records(
        {"2026-12-13": day_facts()}, "gsm-a", tomb, "2026-10-15", "2026-12-20T00:00:00.000Z"
    )
    assert next(r for r in revived if r["day"] == "2026-12-13")["deletedAt"] is None


class FakeFactsRelay(FakeRelay):
    def __init__(self, facts):
        super().__init__([], [])
        self.collections["facts"] = facts


def test_facts_sync_publishes_only_on_change_and_never_touches_other_records():
    foreign = {"id": "plan-rule-1", "kind": "plan.rule", "updatedAt": "2026-01-01"}
    other_pc = {"device": "gsm-other", "records": [{"id": f"gsm.day:{DAY}:gsm-other", "kind": "gsm.day"}]}
    mine_foreign = {"device": "gsm-desk", "records": [foreign]}
    relay = FakeFactsRelay([other_pc, mine_foreign])
    counts = {DAY: day_facts()}
    provider = lambda since: dict(counts)

    first = db.sync_facts_once(relay, "gsm-desk", provider, now=NOON)
    assert first == {"status": "success", "published": True, "days": 1}
    [(collection, device, records)] = relay.published
    assert collection == "facts" and device == "gsm-desk"
    # The foreign record in our envelope is carried over untouched; the other PC's is not ours.
    assert foreign in records
    assert [r["id"] for r in records if r.get("kind") == "gsm.day"] == [f"gsm.day:{DAY}:gsm-desk"]
    assert [r["id"] for r in records if r.get("kind") == "gsm.alive"] == ["gsm.alive:gsm-desk"]

    assert db.sync_facts_once(relay, "gsm-desk", provider, now=NOON + 600)["published"] is False
    assert len(relay.published) == 1

    counts[DAY] = day_facts(cards=5)
    assert db.sync_facts_once(relay, "gsm-desk", provider, now=NOON + 1200)["published"] is True
    [mine] = [r for r in relay.published[-1][2] if r.get("kind") == "gsm.day"]
    assert mine["cardsMined"] == 5 and mine["updatedAt"] == db.iso(NOON + 1200)


def test_facts_provider_gets_the_start_of_the_lookback_day():
    seen = []
    relay = FakeFactsRelay([])
    db.sync_facts_once(relay, "gsm-desk", lambda since: seen.append(since) or {}, now=NOW)
    assert seen == [db.local_midnight(NOW - db.LOOKBACK_SECONDS)]
    # Nothing to report: only the heartbeat goes out.
    assert [[r["kind"] for r in records] for _c, _d, records in relay.published] == [["gsm.alive"]]


def test_heartbeat_is_one_record_rewritten_once_per_local_day():
    relay = FakeFactsRelay([{"device": "gsm-other", "records": [{"id": "gsm.alive:gsm-other", "kind": "gsm.alive"}]}])
    quiet = lambda since: {}
    noon = NOON

    assert db.sync_facts_once(relay, "gsm-desk", quiet, now=noon)["published"] is True
    [beat] = relay.published[-1][2]
    assert beat == {
        "id": "gsm.alive:gsm-desk",
        "kind": "gsm.alive",
        "day": db.local_day(noon),
        "at": db.iso(noon),
        "device": "gsm-desk",
        "updatedAt": db.iso(noon),
        "deletedAt": None,
    }

    # Later the same day: no relay write at all.
    assert db.sync_facts_once(relay, "gsm-desk", quiet, now=noon + 3 * 3600)["published"] is False
    assert len(relay.published) == 1

    # The next day the same record is rewritten, never a second one.
    tomorrow = noon + 86400
    assert db.sync_facts_once(relay, "gsm-desk", quiet, now=tomorrow)["published"] is True
    [again] = relay.published[-1][2]
    assert again["id"] == beat["id"] and again["day"] == db.local_day(tomorrow) and again["at"] == db.iso(tomorrow)


def test_heartbeat_alone_leaves_the_day_counts_as_they_are():
    relay = FakeFactsRelay([])
    db.sync_facts_once(relay, "gsm-desk", lambda since: {DAY: day_facts()}, now=NOW)
    [day_record] = [r for r in relay.published[-1][2] if r["kind"] == "gsm.day"]

    # No provider (stats off): the count is neither refreshed nor tombstoned.
    tomorrow = NOW + 86400
    result = db.sync_facts_once(relay, "gsm-desk", None, now=tomorrow)
    assert result == {"status": "success", "published": True, "days": 1}
    kinds = {r["kind"]: r for r in relay.published[-1][2]}
    assert kinds["gsm.day"] == day_record and kinds["gsm.alive"]["day"] == db.local_day(tomorrow)


def config(sync=True, no_stats=False):
    return lambda: SimpleNamespace(
        advanced=SimpleNamespace(
            drossel_reading_sync=sync, drossel_category="JP Immersion", dont_collect_stats=no_stats
        )
    )


def test_run_now_publishes_facts_even_without_a_category(monkeypatch):
    relay = FakeFactsRelay([])
    monkeypatch.setattr(db, "get_config", config())
    monkeypatch.setattr(db, "load_drossel_relay", lambda: ("https://relay", "s"))
    monkeypatch.setattr(db, "DrosselRelay", lambda url, secret: relay)
    monkeypatch.setattr(db, "gsm_daily_facts", lambda since: {DAY: day_facts()})
    result = db.run_now()
    assert result["status"] == "error" and result["days"] == 1
    assert [c for c, _d, _r in relay.published] == ["facts"]


def test_run_now_sends_only_the_heartbeat_when_stats_are_off_and_nothing_when_sync_is_off(monkeypatch):
    relay = FakeFactsRelay([])
    monkeypatch.setattr(db, "load_drossel_relay", lambda: ("https://relay", "s"))
    monkeypatch.setattr(db, "DrosselRelay", lambda url, secret: relay)
    monkeypatch.setattr(db, "gsm_daily_facts", lambda since: {DAY: day_facts()})

    # Stats off: no day counts, only the heartbeat.
    monkeypatch.setattr(db, "get_config", config(no_stats=True))
    assert "days" not in db.run_now()
    assert [[r["kind"] for r in records] for _c, _d, records in relay.published] == [["gsm.alive"]]
    # Sync off: nothing at all, not even the heartbeat.
    monkeypatch.setattr(db, "get_config", config(sync=False))
    assert db.run_now()["status"] == "disabled"
    assert len(relay.published) == 1


def test_run_now_is_silent_when_the_relay_is_down(monkeypatch):
    class Down:
        def envelopes(self, collection):
            raise db.requests.ConnectionError("offline")

    monkeypatch.setattr(db, "get_config", config())
    monkeypatch.setattr(db, "load_drossel_relay", lambda: ("https://relay", "s"))
    monkeypatch.setattr(db, "DrosselRelay", lambda url, secret: Down())
    result = db.run_now()
    assert result["status"] == "error" and "ConnectionError" in result["error"]
    assert "days" not in result


def test_gsm_daily_facts_count_cards_on_the_lines_day(monkeypatch):
    from GameSentenceMiner.util.database.db import GameLinesTable
    from GameSentenceMiner.web import stats

    d1 = db.local_midnight(NOW)
    rows = [
        # (game key, timestamp, text, note_ids, screenshot_in_anki, audio_in_anki)
        ("g1", d1 + 100, "一行目", '["1", "2"]', "", ""),
        ("g1", d1 + 200, "二行目", "[]", "shot.webp", ""),
        ("g2", d1 + 300, "三行", None, "", ""),
        ("g1", d1 - 100, "昨日", "[]", "", ""),
    ]
    seen = []
    monkeypatch.setattr(GameLinesTable._db, "fetchall", lambda sql, params: seen.append(params) or rows)
    monkeypatch.setattr(stats, "calculate_actual_reading_time", lambda ts, texts: 10.0 * len(ts))

    assert db.gsm_daily_facts(d1 - 86400) == {
        db.local_day(d1): {"cardsMined": 3, "chars": 8, "readingSec": 30.0},
        db.local_day(d1 - 100): {"cardsMined": 0, "chars": 2, "readingSec": 10.0},
    }
    assert seen == [(d1 - 86400,)]
