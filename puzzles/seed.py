"""One-off: load the five puzzles from Desktop/Puzzle App Idea.

Run from the repo folder:  python -I -m puzzles.seed
Safe to re-run: a game and ply already stored is skipped.
"""
from __future__ import annotations

from puzzles import store
from puzzles.lichess import fetch_game, parse_url

SEEDS = [
    ("https://lichess.org/QqtFebDK/white#58", "2r5/6pk/1R4rp/5Q2/P7/4qP1P/6P1/1R4K1 w - - 0 30"),
    ("https://lichess.org/game/cFNTL136/black#75", "r5k1/4r3/pQ6/1p5q/2pPR1p1/R2B1p2/5P2/6K1 b - - 0 38"),
    ("https://lichess.org/Vw57S8Ia/black#85", "8/8/5p2/1p1p2k1/p2P1P2/P1P2K2/2P5/8 b - - 0 43"),
]


def backfill_meta(connection) -> None:
    """Fetch the one-line game description for any puzzle that has none."""
    for row in connection.execute("SELECT id, game_id, ply FROM puzzles WHERE meta = ''").fetchall():
        try:
            store.set_meta(connection, row["id"], fetch_game(row["game_id"], row["ply"])[1])
        except Exception as exc:
            print(f"no details for {row['game_id']}: {exc}")


def main() -> None:
    with store.connect() as connection:
        for url, fen in SEEDS:
            game_id, orientation, ply = parse_url(url)
            added = store.add_puzzle(
                connection, lichess_url=url, game_id=game_id, orientation=orientation, ply=ply, fen=fen
            )
            print(("added   " if added else "skipped ") + url)
        backfill_meta(connection)


if __name__ == "__main__":
    main()
