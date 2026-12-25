"""Puzzle storage: its own SQLite file, separate from the games database.

Because it is a separate file, rebuilding games.db from the PGN never touches
the puzzles.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime
from pathlib import Path

PUZZLES_DB_PATH = Path(os.getenv("PGN_EXPLORER_PUZZLES_DB_PATH", "data/puzzles.db"))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS puzzles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lichess_url TEXT NOT NULL,
    game_id TEXT NOT NULL,
    orientation TEXT NOT NULL,
    ply INTEGER NOT NULL,
    fen TEXT NOT NULL,
    solution TEXT NOT NULL DEFAULT '',
    meta TEXT NOT NULL DEFAULT '',
    added_on TEXT NOT NULL,
    UNIQUE (game_id, ply)
)
"""

UNTAGGED = "\0untagged"  # filter choice for puzzles with no tag; never stored as a tag

_TAGS_SCHEMA = """
CREATE TABLE IF NOT EXISTS puzzle_tags (
    puzzle_id INTEGER NOT NULL,
    tag TEXT NOT NULL,
    PRIMARY KEY (puzzle_id, tag)
)
"""

_ATTEMPTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS puzzle_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    puzzle_id INTEGER NOT NULL,
    success INTEGER NOT NULL,
    attempted_at TEXT NOT NULL
)
"""


def connect(path: Path | str = PUZZLES_DB_PATH) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute(_SCHEMA)
    connection.execute(_TAGS_SCHEMA)
    connection.execute(_ATTEMPTS_SCHEMA)
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(puzzles)")}
    if "notes" in columns:
        connection.execute("ALTER TABLE puzzles RENAME COLUMN notes TO solution")
        connection.commit()
    if "phase" in columns:
        connection.execute("ALTER TABLE puzzles DROP COLUMN phase")
        connection.commit()
    if "lichess_puzzle_id" not in columns:
        connection.execute("ALTER TABLE puzzles ADD COLUMN lichess_puzzle_id TEXT NOT NULL DEFAULT ''")
        connection.commit()
    if "meta" not in columns:
        connection.execute("ALTER TABLE puzzles ADD COLUMN meta TEXT NOT NULL DEFAULT ''")
        connection.commit()
    return connection


def add_puzzle(connection, *, lichess_url, game_id, orientation, ply, fen, solution="", meta="", lichess_puzzle_id="") -> bool:
    """Insert a puzzle. Returns False if that game and ply is already stored."""
    cursor = connection.execute(
        "INSERT OR IGNORE INTO puzzles (lichess_url, game_id, orientation, ply, fen, solution, meta, lichess_puzzle_id, added_on)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (lichess_url, game_id, orientation, ply, fen, solution, meta, lichess_puzzle_id, date.today().isoformat()),
    )
    connection.commit()
    return cursor.rowcount == 1


def list_puzzle_ids(connection, tags: tuple[str, ...] = ()) -> list[int]:
    """All puzzle ids, or only those carrying at least one of `tags` (UNTAGGED means no tag at all)."""
    if not tags:
        rows = connection.execute("SELECT id FROM puzzles ORDER BY id").fetchall()
        return [int(row["id"]) for row in rows]
    real_tags = tuple(tag for tag in tags if tag != UNTAGGED)
    clauses, params = [], list(real_tags)
    if real_tags:
        clauses.append(f"id IN (SELECT puzzle_id FROM puzzle_tags WHERE tag IN ({', '.join('?' * len(real_tags))}))")
    if UNTAGGED in tags:
        clauses.append("id NOT IN (SELECT puzzle_id FROM puzzle_tags)")
    rows = connection.execute(f"SELECT id FROM puzzles WHERE {' OR '.join(clauses)} ORDER BY id", params).fetchall()
    return [int(row["id"]) for row in rows]


def tags_in_use(connection) -> list[str]:
    """Only tags that at least one puzzle carries, so an empty tag never shows."""
    rows = connection.execute("SELECT DISTINCT tag FROM puzzle_tags ORDER BY tag COLLATE NOCASE").fetchall()
    return [row["tag"] for row in rows]


def tag_counts(connection) -> dict[str, int]:
    """Each tag in use with the number of puzzles carrying it."""
    rows = connection.execute(
        "SELECT tag, COUNT(*) AS n FROM puzzle_tags GROUP BY tag ORDER BY tag COLLATE NOCASE"
    ).fetchall()
    return {row["tag"]: int(row["n"]) for row in rows}


def untagged_count(connection) -> int:
    return int(connection.execute(
        "SELECT COUNT(*) FROM puzzles WHERE id NOT IN (SELECT puzzle_id FROM puzzle_tags)"
    ).fetchone()[0])


def get_tags(connection, puzzle_id: int) -> list[str]:
    rows = connection.execute(
        "SELECT tag FROM puzzle_tags WHERE puzzle_id = ? ORDER BY tag COLLATE NOCASE", (puzzle_id,)
    ).fetchall()
    return [row["tag"] for row in rows]


def set_tags(connection, puzzle_id: int, tags) -> None:
    cleaned: dict[str, str] = {}
    for tag in tags:
        tag = " ".join(str(tag).split())
        if tag:
            cleaned.setdefault(tag.lower(), tag)
    connection.execute("DELETE FROM puzzle_tags WHERE puzzle_id = ?", (puzzle_id,))
    connection.executemany(
        "INSERT INTO puzzle_tags (puzzle_id, tag) VALUES (?, ?)", [(puzzle_id, tag) for tag in cleaned.values()]
    )
    connection.commit()


def find_puzzle_id(connection, game_id: str, ply: int) -> int | None:
    row = connection.execute("SELECT id FROM puzzles WHERE game_id = ? AND ply = ?", (game_id, ply)).fetchone()
    return int(row["id"]) if row else None


def same_position_puzzle(connection, fen: str):
    """A stored puzzle with the same board, side to move and castling, whichever game it came from."""
    key = " ".join(fen.split()[:4])
    for row in connection.execute("SELECT id, fen, game_id, ply, meta FROM puzzles"):
        if " ".join(row["fen"].split()[:4]) == key:
            return row
    return None


def count_from_game(connection, game_id: str) -> int:
    return int(connection.execute("SELECT COUNT(*) FROM puzzles WHERE game_id = ?", (game_id,)).fetchone()[0])


def get_puzzle(connection, puzzle_id: int):
    return connection.execute("SELECT * FROM puzzles WHERE id = ?", (puzzle_id,)).fetchone()


def update_puzzle(connection, puzzle_id: int, *, solution: str) -> None:
    connection.execute("UPDATE puzzles SET solution = ? WHERE id = ?", (solution, puzzle_id))
    connection.commit()


def delete_puzzle(connection, puzzle_id: int) -> None:
    connection.execute("DELETE FROM puzzle_tags WHERE puzzle_id = ?", (puzzle_id,))
    connection.execute("DELETE FROM puzzle_attempts WHERE puzzle_id = ?", (puzzle_id,))
    connection.execute("DELETE FROM puzzles WHERE id = ?", (puzzle_id,))
    connection.commit()


def set_meta(connection, puzzle_id: int, meta: str) -> None:
    connection.execute("UPDATE puzzles SET meta = ? WHERE id = ?", (meta, puzzle_id))
    connection.commit()


def record_attempt(connection, puzzle_id: int, success: bool) -> None:
    connection.execute(
        "INSERT INTO puzzle_attempts (puzzle_id, success, attempted_at) VALUES (?, ?, ?)",
        (puzzle_id, int(success), datetime.now().isoformat(timespec="seconds")),
    )
    connection.commit()


def undo_last_attempt(connection, puzzle_id: int) -> None:
    connection.execute(
        "DELETE FROM puzzle_attempts WHERE id = (SELECT MAX(id) FROM puzzle_attempts WHERE puzzle_id = ?)",
        (puzzle_id,),
    )
    connection.commit()


def attempt_summary(connection, puzzle_id: int) -> tuple[int, int]:
    """Return (attempts, successes)."""
    row = connection.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(success), 0) AS ok FROM puzzle_attempts WHERE puzzle_id = ?",
        (puzzle_id,),
    ).fetchone()
    return int(row["n"]), int(row["ok"])


def has_lichess_puzzle(connection, lichess_puzzle_id: str) -> bool:
    row = connection.execute("SELECT 1 FROM puzzles WHERE lichess_puzzle_id = ?", (lichess_puzzle_id,)).fetchone()
    return row is not None
