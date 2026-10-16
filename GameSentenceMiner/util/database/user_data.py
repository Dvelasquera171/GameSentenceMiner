"""Let users wipe their own reading history, always keeping a restorable backup first."""

from __future__ import annotations

import os
import time

from GameSentenceMiner.util.config.configuration import logger
from GameSentenceMiner.util.database.db import GameLinesTable

# Child tables first so nothing points at a deleted game. Settings, goals and Anki data are kept.
READING_DATA_TABLES = (
    "session_quiz_attempts",
    "session_reviews",
    "reading_sessions",
    "game_daily_rollup",
    "daily_stats_rollup",
    "archived_word_stats",
    "archived_game_days",
    "game_lines",
    "games",
)


def _existing_tables(db):
    return [table for table in READING_DATA_TABLES if db.table_exists(table)]


def reading_data_summary():
    db = GameLinesTable._db
    counts = {table: db.fetchone(f"SELECT COUNT(*) FROM {table}")[0] for table in _existing_tables(db)}
    return {"games": counts.get("games", 0), "lines": counts.get("game_lines", 0), "tables": counts}


def create_safety_backup(label="before-reset"):
    db = GameLinesTable._db
    # Not named gsm_* so the daily backup rotation never prunes it.
    backup_dir = os.path.join(os.path.dirname(db.db_path), "backup", "database")
    os.makedirs(backup_dir, exist_ok=True)
    path = os.path.join(backup_dir, f"{label}_{time.strftime('%Y%m%d-%H%M%S')}.db")
    db.backup(path)
    return path


def delete_game_side_data(game_ids):
    """Remove sessions, reviews and per-game rollups that outlive a deleted game."""
    ids = [gid for gid in dict.fromkeys(game_ids) if gid]
    if not ids:
        return 0

    def op(conn):
        deleted = 0
        for start in range(0, len(ids), 200):
            chunk = tuple(ids[start : start + 200])
            marks = ",".join("?" for _ in chunk)
            deleted += conn.execute(
                f"DELETE FROM session_quiz_attempts WHERE review_id IN "
                f"(SELECT id FROM session_reviews WHERE game_key IN ({marks}))",
                chunk,
            ).rowcount
            for table, column in (
                ("session_reviews", "game_key"),
                ("reading_sessions", "game_key"),
                ("game_daily_rollup", "game_id"),
            ):
                deleted += conn.execute(f"DELETE FROM {table} WHERE {column} IN ({marks})", chunk).rowcount
        return deleted

    db = GameLinesTable._db
    if not all(db.table_exists(t) for t in ("session_quiz_attempts", "session_reviews", "reading_sessions")):
        return 0
    return db.run_transaction(op)


def delete_all_reading_data():
    """Back up, then delete every game, anime and line GSM has recorded."""
    from GameSentenceMiner.util.database.games_table import GamesTable
    from GameSentenceMiner.web.game_profiles import invalidate_game_profiles_cache

    db = GameLinesTable._db
    if db.read_only:
        raise RuntimeError("Database is read-only")
    before = reading_data_summary()
    backup_path = create_safety_backup()
    tables = _existing_tables(db)

    def op(conn):
        return {table: conn.execute(f"DELETE FROM {table} WHERE 1=1").rowcount for table in tables}

    deleted = db.run_transaction(op)
    GamesTable.clear_name_id_cache()
    invalidate_game_profiles_cache()
    logger.warning(
        f"User reset reading data: removed {before['games']} games and {before['lines']} lines. Backup: {backup_path}"
    )
    return {"backup_path": backup_path, "deleted": deleted, "games": before["games"], "lines": before["lines"]}
