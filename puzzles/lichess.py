"""Turn a lichess game link into a game ID, orientation, ply and FEN."""
from __future__ import annotations

import re
import urllib.request
from io import StringIO

import chess
import chess.pgn

_URL_RE = re.compile(
    r"lichess\.org/(?:game/)?(?P<id>[A-Za-z0-9]{8})(?:[A-Za-z0-9]{4})?"
    r"(?:/(?P<orientation>white|black))?(?:#(?P<ply>\d+))?"
)


def parse_url(url: str) -> tuple[str, str, int]:
    """Return (game_id, orientation, ply). Orientation defaults to white, ply to 0."""
    match = _URL_RE.search(url.strip())
    if match is None:
        raise ValueError("That does not look like a lichess game link.")
    return match["id"], match["orientation"] or "white", int(match["ply"] or 0)


def _meta_line(headers) -> str:
    def player(name: str, elo: str) -> str:
        name = headers.get(name, "?")
        return f"{name} ({headers.get(elo)})" if headers.get(elo, "?") not in ("?", "") else name

    parts = [
        f"{player('White', 'WhiteElo')} v {player('Black', 'BlackElo')}",
        headers.get("UTCDate", headers.get("Date", "?")),
        headers.get("Result", "?"),
        headers.get("Event", ""),
    ]
    return " · ".join(part for part in parts if part and part != "?")


def fetch_game(game_id: str, ply: int) -> tuple[str, str]:
    """Download the game from lichess. Return (FEN after `ply` half-moves, one-line description)."""
    request = urllib.request.Request(
        f"https://lichess.org/game/export/{game_id}?clocks=false&evals=false&opening=false",
        headers={"Accept": "application/x-chess-pgn", "User-Agent": "pgn-explorer-puzzles"},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        pgn_text = response.read().decode("utf-8")
    game = chess.pgn.read_game(StringIO(pgn_text))
    if game is None:
        raise ValueError("Lichess returned no game for that ID.")
    board = game.board()
    for index, move in enumerate(game.mainline_moves()):
        if index == ply:
            break
        board.push(move)
    if board.ply() != ply:
        raise ValueError(f"The game has only {board.ply()} plies, so ply {ply} does not exist.")
    return board.fen(), _meta_line(game.headers)


def fetch_fen(game_id: str, ply: int) -> str:
    return fetch_game(game_id, ply)[0]
