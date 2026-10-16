from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest

from GameSentenceMiner.util.database.db import GameLinesTable, SQLiteDB
from GameSentenceMiner.util.database.game_daily_rollup_table import GameDailyRollupTable
from GameSentenceMiner.util.database.games_table import GamesTable
from GameSentenceMiner.util.database.session_review_tables import (
    ReadingSessionsTable,
    SessionQuizAttemptsTable,
    SessionReviewsTable,
)
from GameSentenceMiner.util.database.stats_rollup_table import StatsRollupTable

TABLES = (
    GameLinesTable,
    GamesTable,
    GameDailyRollupTable,
    StatsRollupTable,
    ReadingSessionsTable,
    SessionReviewsTable,
    SessionQuizAttemptsTable,
)


@pytest.fixture
def user_db(monkeypatch, tmp_path):
    db = SQLiteDB(str(tmp_path / "gsm.db"))
    for table in TABLES:
        monkeypatch.setattr(table, "_db", table._db)
        table.set_db(db)
    for game_id in ("a", "b"):
        GamesTable(id=game_id, title_original=game_id.upper()).save()
        GameLinesTable(id=game_id + "1", game_id=game_id, game_name=game_id.upper(), line_text="日本語").save()
        db.execute("INSERT INTO reading_sessions (game_key, game_name) VALUES (?, ?)", (game_id, game_id), commit=True)
        review = db.execute(
            "INSERT INTO session_reviews (game_key, game_name) VALUES (?, ?)", (game_id, game_id), commit=True
        )
        db.execute("INSERT INTO session_quiz_attempts (review_id) VALUES (?)", (review.lastrowid,), commit=True)
        db.execute("INSERT INTO game_daily_rollup (date, game_id) VALUES ('2026-01-01', ?)", (game_id,), commit=True)
    yield db
    db.close()


def count(db, table, where="1=1", params=()):
    return db.fetchone(f"SELECT COUNT(*) FROM {table} WHERE {where}", params)[0]


def test_delete_game_side_data_only_touches_that_game(user_db):
    from GameSentenceMiner.util.database.user_data import delete_game_side_data

    delete_game_side_data(["a"])
    for table, column in (
        ("reading_sessions", "game_key"),
        ("session_reviews", "game_key"),
        ("game_daily_rollup", "game_id"),
    ):
        assert count(user_db, table, f"{column}='a'") == 0
        assert count(user_db, table, f"{column}='b'") == 1
    assert count(user_db, "session_quiz_attempts") == 1


def test_reset_backs_up_then_clears_reading_data(user_db, monkeypatch):
    from flask import Flask

    from GameSentenceMiner.web.database_maintenance_api import register_database_maintenance_routes

    monkeypatch.setattr(
        "GameSentenceMiner.web.database_maintenance_api.get_background_work_pool",
        lambda: SimpleNamespace(submit=lambda fn: fn()),
    )
    app = Flask(__name__)
    register_database_maintenance_routes(app)
    client = app.test_client()

    assert client.get("/api/database/reading-data").get_json()["games"] == 2
    assert client.post("/api/database/reading-data/reset", json={"confirm": True}).status_code == 400
    job = client.post("/api/database/reading-data/reset", json={"confirm": "DELETE"})
    assert job.status_code == 202
    result = client.get("/api/database/maintenance/jobs/" + job.get_json()["id"]).get_json()["result"]

    assert result["games"] == 2 and result["lines"] == 2
    for table in ("games", "game_lines", "reading_sessions", "session_reviews", "game_daily_rollup"):
        assert count(user_db, table) == 0
    backup = sqlite3.connect(result["backup_path"])
    try:
        assert backup.execute("SELECT COUNT(*) FROM game_lines").fetchone()[0] == 2
    finally:
        backup.close()
