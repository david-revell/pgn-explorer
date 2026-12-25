"""Import the puzzles Lichess has made from a player's games (lichess.org/training/of-player?name=...).

Run from the repo folder:  python -m puzzles.import_lichess peletis
Safe to re-run: a puzzle already stored (same Lichess puzzle, game and move, or position) is skipped.
Each puzzle gets its solution text, its Lichess themes as tags, and the game link and details.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request

import chess

from puzzles import store
from puzzles.lichess import fetch_game

_HEADERS = {"User-Agent": "pgn-explorer-puzzles"}
_PAUSE_SECONDS = 1.2


def _get(url: str) -> str:
    """One request at a time, as Lichess asks; wait a minute and retry if it says slow down."""
    for _ in range(3):
        time.sleep(_PAUSE_SECONDS)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=_HEADERS), timeout=30) as response:
                return response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
            print("Lichess said slow down; waiting a minute...")
            time.sleep(60)
    raise RuntimeError(f"Lichess kept refusing {url}")


def list_puzzles(name: str) -> list[tuple[str, str]]:
    """Return (puzzle id, board placement shown on the page) for every puzzle of the player."""
    found: list[tuple[str, str]] = []
    page = 1
    while True:
        html = _get(f"https://lichess.org/training/of-player?name={name}&page={page}")
        items = re.findall(r'href="/training/(\w{5})" data-state="([^",]*)', html)
        new_items = [item for item in items if item not in found]
        if not new_items:  # Lichess repeats the last page for page numbers past the end
            return found
        found.extend(new_items)
        page += 1


def _pretty_theme(theme: str) -> str:
    words = re.sub(r"(?<!^)(?=[A-Z]|\d)", " ", theme).lower()
    return words[:1].upper() + words[1:]


def _solution_text(fen: str, uci_moves: list[str]) -> str:
    board = chess.Board(fen)
    parts: list[str] = []
    for index, uci in enumerate(uci_moves):
        move = chess.Move.from_uci(uci)
        if board.turn == chess.WHITE:
            parts.append(f"{board.fullmove_number}. {board.san(move)}")
        elif index == 0:
            parts.append(f"{board.fullmove_number}... {board.san(move)}")
        else:
            parts.append(board.san(move))
        board.push(move)
    return " ".join(parts)


def import_one(connection, puzzle_id: str, page_placement: str) -> str:
    data = json.loads(_get(f"https://lichess.org/api/puzzle/{puzzle_id}"))
    puzzle, game_id = data["puzzle"], data["game"]["id"]
    # The puzzle position is the game one half-move after initialPly (the opponent's last move).
    ply = puzzle["initialPly"] + 1
    fen, game_meta = fetch_game(game_id, ply)
    time.sleep(_PAUSE_SECONDS)
    if fen.split()[0] != page_placement:
        return "skipped (position did not match Lichess's own board)"
    board = chess.Board(fen)
    orientation = "white" if board.turn == chess.WHITE else "black"
    if store.find_puzzle_id(connection, game_id, ply):
        return "skipped (that game and move is already a puzzle)"
    if store.same_position_puzzle(connection, fen):
        return "skipped (that position is already a puzzle)"
    meta = f"{game_meta} · [Lichess puzzle {puzzle_id}](https://lichess.org/training/{puzzle_id}), rating {puzzle['rating']}"
    store.add_puzzle(
        connection, lichess_url=f"https://lichess.org/{game_id}/{orientation}#{ply}", game_id=game_id,
        orientation=orientation, ply=ply, fen=fen, solution=_solution_text(fen, puzzle["solution"]),
        meta=meta, lichess_puzzle_id=puzzle_id,
    )
    store.set_tags(connection, store.find_puzzle_id(connection, game_id, ply), [_pretty_theme(t) for t in puzzle["themes"]])
    return "added"


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "peletis"
    puzzles = list_puzzles(name)
    print(f"{len(puzzles)} puzzles listed for {name}")
    counts: dict[str, int] = {}
    with store.connect() as connection:
        for number, (puzzle_id, placement) in enumerate(puzzles, start=1):
            if store.has_lichess_puzzle(connection, puzzle_id):
                result = "skipped (already imported)"
            else:
                try:
                    result = import_one(connection, puzzle_id, placement)
                except Exception as exc:
                    result = f"failed: {exc}"
            key = result.split(" (")[0].split(":")[0]
            counts[key] = counts.get(key, 0) + 1
            print(f"{number}/{len(puzzles)} {puzzle_id}: {result}", flush=True)
    print(counts)


if __name__ == "__main__":
    main()
