from __future__ import annotations

from pathlib import Path
from io import StringIO

import chess
import chess.pgn
import pandas as pd
import streamlit as st

from import_pgn import DEFAULT_PGN_PATH, import_archive
from src.aliases import load_alias_table, resolve_player_aliases
from src.config import APP_CONFIG
from src.db import (
    DEFAULT_DB_PATH,
    database_has_required_schema,
    delete_games,
    delete_move_evaluation,
    delete_move_note,
    delete_position_note,
    get_connection,
    initialize_database,
    renumber_games,
    upsert_move_evaluation,
    upsert_move_note,
    upsert_position_note,
)
from src.move_text import parse_move_text
from src.pgn_source import delete_games_from_pgn, get_eco_by_game_number, load_pgn_source_session, save_eco_updates, validate_eco
from src.queries import (
    load_data_review_counts,
    load_data_review_games,
    load_game_by_id,
    load_games,
    load_games_by_position,
    load_move_evaluations_by_position,
    load_move_notes_by_position,
    load_move_summary_by_position,
    load_move_summary,
    load_next_moves_by_position,
    load_opening_by_position,
    load_openings_by_position_keys,
    load_pgn_export,
    load_player_summary,
    load_player_summary_by_position,
    load_position_note,
    load_quality_counts,
)
from puzzles.page import render_puzzles_page
from src.positions import build_position_history, build_position_key, normalize_fen
from src.viewer import (
    build_board_from_san_sequence,
    format_position_label,
    render_clickable_move_summary,
    render_board,
    render_game_summary,
    render_game_with_board,
    render_overall_record,
    render_player_summary,
    render_quality_summary,
)

PLAYER_USERNAMES = "peletis"


def _get_db_version_token() -> int:
    try:
        return DEFAULT_DB_PATH.stat().st_mtime_ns
    except FileNotFoundError:
        return 0


@st.cache_data(show_spinner=False)
def _load_quality_counts_cached(_db_version: int, usernames: str) -> dict[str, int]:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_quality_counts(connection, usernames)


@st.cache_data(show_spinner=False)
def _load_player_summary_cached(
    _db_version: int,
    usernames: str,
    move_sequence: tuple[str, ...],
    position_label: str,
    player: str,
    color: str,
    result: str,
    opening: str,
) -> pd.DataFrame:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_player_summary(
            connection=connection,
            usernames=usernames,
            move_sequence=move_sequence,
            position_label=position_label,
            player=player,
            color=color,
            result=result,
            opening=opening,
        )


@st.cache_data(show_spinner=False)
def _load_player_summary_by_position_cached(
    _db_version: int,
    position_key: str,
    usernames: str,
    position_label: str,
    player: str,
    color: str,
    result: str,
    opening: str,
) -> pd.DataFrame:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_player_summary_by_position(
            connection=connection,
            position_key=position_key,
            usernames=usernames,
            position_label=position_label,
            player=player,
            color=color,
            result=result,
            opening=opening,
        )


@st.cache_data(show_spinner=False)
def _load_move_summary_cached(
    _db_version: int,
    usernames: str,
    side: str,
    move_sequence: tuple[str, ...],
    player: str,
    color: str,
    result: str,
    opening: str,
) -> pd.DataFrame:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_move_summary(
            connection=connection,
            usernames=usernames,
            side=side,
            move_sequence=move_sequence,
            player=player,
            color=color,
            result=result,
            opening=opening,
        )


@st.cache_data(show_spinner=False)
def _load_move_summary_by_position_cached(
    _db_version: int,
    fen: str,
    usernames: str,
    side: str,
    player: str,
    color: str,
    result: str,
    opening: str,
) -> pd.DataFrame:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_move_summary_by_position(
            connection=connection,
            fen=fen,
            usernames=usernames,
            side=side,
            player=player,
            color=color,
            result=result,
            opening=opening,
        )


@st.cache_data(show_spinner=False)
def _load_games_cached(
    _db_version: int,
    move_sequence: tuple[str, ...],
    player: str,
    color: str,
    result: str,
    opening: str,
    usernames: str,
    limit: int,
) -> pd.DataFrame:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_games(
            connection=connection,
            move_sequence=move_sequence,
            player=player,
            color=color,
            result=result,
            opening=opening,
            usernames=usernames,
            limit=limit,
        )


@st.cache_data(show_spinner=False)
def _load_games_by_position_cached(
    _db_version: int,
    fen: str,
    player: str,
    color: str,
    result: str,
    opening: str,
    usernames: str,
    limit: int,
) -> pd.DataFrame:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_games_by_position(
            connection,
            fen,
            player=player,
            color=color,
            result=result,
            opening=opening,
            usernames=usernames,
            limit=limit,
        )


@st.cache_data(show_spinner=False)
def _load_move_evaluations_by_position_cached(
    _db_version: int,
    fen: str,
) -> dict[str, str]:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_move_evaluations_by_position(connection, fen)


def _on_move_evaluation_change(position_key: str, move_san: str, session_key: str) -> None:
    value = st.session_state[session_key].strip()
    with get_connection(DEFAULT_DB_PATH) as connection:
        if value:
            upsert_move_evaluation(connection, position_key, move_san, value)
        else:
            delete_move_evaluation(connection, position_key, move_san)
    st.cache_data.clear()


@st.cache_data(show_spinner=False)
def _load_move_notes_by_position_cached(
    _db_version: int,
    fen: str,
) -> dict[str, str]:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_move_notes_by_position(connection, fen)


def _on_move_note_change(position_key: str, move_san: str, session_key: str) -> None:
    value = st.session_state[session_key].strip()
    with get_connection(DEFAULT_DB_PATH) as connection:
        if value:
            upsert_move_note(connection, position_key, move_san, value)
        else:
            delete_move_note(connection, position_key, move_san)
    st.cache_data.clear()


@st.cache_data(show_spinner=False)
def _load_position_note_cached(
    _db_version: int,
    fen: str,
) -> str:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_position_note(connection, fen)


def _on_position_note_change(position_key: str, session_key: str) -> None:
    value = st.session_state[session_key].strip()
    with get_connection(DEFAULT_DB_PATH) as connection:
        if value:
            upsert_position_note(connection, position_key, value)
        else:
            delete_position_note(connection, position_key)
    st.cache_data.clear()


@st.cache_data(show_spinner=False)
def _load_next_moves_by_position_cached(
    _db_version: int,
    fen: str,
) -> pd.DataFrame:
    with get_connection(DEFAULT_DB_PATH) as connection:
        return load_next_moves_by_position(connection, fen)


@st.cache_data(show_spinner=False)
def _load_opening_by_position_cached(
    _db_version: int,
    fen: str,
) -> dict[str, str] | None:
    with get_connection(DEFAULT_DB_PATH) as connection:
        row = load_opening_by_position(connection, fen)
    if row is None:
        return None
    return {
        "eco": str(row["eco"]),
        "name": str(row["name"]),
        "pgn": str(row["pgn"]),
        "uci": str(row["uci"]),
        "position_key": str(row["position_key"]),
    }


@st.cache_data(show_spinner=False)
def _load_latest_opening_for_move_sequence_cached(
    _db_version: int,
    move_sequence: tuple[str, ...],
) -> dict[str, str] | None:
    position_history = build_position_history(move_sequence)
    with get_connection(DEFAULT_DB_PATH) as connection:
        opening_map = load_openings_by_position_keys(connection, position_history)

    for position_key in reversed(position_history):
        row = opening_map.get(position_key)
        if row is not None:
            return {
                "eco": str(row["eco"]),
                "name": str(row["name"]),
                "pgn": str(row["pgn"]),
                "uci": str(row["uci"]),
                "position_key": str(row["position_key"]),
            }
    return None


@st.cache_data(show_spinner=False)
def _load_latest_opening_for_seed_and_moves_cached(
    _db_version: int,
    seed_fen: str,
    move_sequence: tuple[str, ...],
) -> dict[str, str] | None:
    board = chess.Board(seed_fen)
    position_history = [build_position_key(board)]
    for san_move in move_sequence:
        board.push(board.parse_san(san_move))
        position_history.append(build_position_key(board))

    with get_connection(DEFAULT_DB_PATH) as connection:
        opening_map = load_openings_by_position_keys(connection, position_history)

    for position_key in reversed(position_history):
        row = opening_map.get(position_key)
        if row is not None:
            return {
                "eco": str(row["eco"]),
                "name": str(row["name"]),
                "pgn": str(row["pgn"]),
                "uci": str(row["uci"]),
                "position_key": str(row["position_key"]),
            }
    return None


def _render_opening_label(opening: dict[str, str] | None) -> None:
    if opening is None:
        st.caption("No named position match yet.")
        return

    opening_text = f"{opening['eco']} {opening['name']}"
    if opening["pgn"].strip():
        opening_text = f"{opening_text}<br>{opening['pgn'].strip()}"
    st.caption(opening_text, unsafe_allow_html=True)


_POSITION_NOTE_LINE_WIDTH = 100
_POSITION_NOTE_MIN_HEIGHT = 90
_POSITION_NOTE_MAX_HEIGHT = 600


def _position_note_height(text: str) -> int:
    wrapped_lines = sum(
        max(1, (len(line) + _POSITION_NOTE_LINE_WIDTH - 1) // _POSITION_NOTE_LINE_WIDTH)
        for line in (text.split("\n") if text else [""])
    )
    height = 45 + wrapped_lines * 24
    return max(_POSITION_NOTE_MIN_HEIGHT, min(height, _POSITION_NOTE_MAX_HEIGHT))


def _render_position_note(current_fen: str, db_version: int) -> None:
    position_key = normalize_fen(current_fen)
    note_key = f"position_note_{position_key}"
    if note_key not in st.session_state:
        st.session_state[note_key] = _load_position_note_cached(db_version, current_fen)

    st.text_area(
        "Position notes",
        key=note_key,
        height=_position_note_height(st.session_state[note_key]),
        placeholder="This position doesn't have any notes yet — add some here.",
        on_change=_on_position_note_change,
        args=(position_key, note_key),
    )


def _get_pending_eco_updates() -> dict[int, str]:
    pending = st.session_state.get("pending_eco_updates")
    if pending is None:
        pending = {}
        st.session_state["pending_eco_updates"] = pending
    return pending


def _load_or_get_pgn_session(force_reload: bool = False):
    if force_reload or "pgn_source_session" not in st.session_state:
        st.session_state["pgn_source_session"] = load_pgn_source_session(DEFAULT_PGN_PATH)
    return st.session_state["pgn_source_session"]


def _parse_move_text_from_fen(fen: str, move_text: str) -> tuple[str, ...]:
    cleaned_text = move_text.strip()
    if not cleaned_text:
        return ()

    if cleaned_text.split()[-1] not in {"1-0", "0-1", "1/2-1/2", "*"}:
        cleaned_text = f"{cleaned_text} *"

    game_text = f'[Event "?"]\n[SetUp "1"]\n[FEN "{fen}"]\n\n{cleaned_text}'
    game = chess.pgn.read_game(StringIO(game_text))
    if game is None:
        raise ValueError("Could not parse move text.")

    board = game.board()
    san_moves: list[str] = []
    for move in game.mainline_moves():
        san_moves.append(board.san(move))
        board.push(move)
    return tuple(san_moves)


def _format_position_label_from_board(board: chess.Board, move_sequence: tuple[str, ...]) -> str:
    if not move_sequence:
        return ""

    formatted_board = board.copy()
    parts: list[str] = []
    for san_move in move_sequence:
        if formatted_board.turn == chess.WHITE:
            parts.append(f"{formatted_board.fullmove_number}. {san_move}")
        else:
            parts.append(f"{formatted_board.fullmove_number}... {san_move}")
        formatted_board.push(formatted_board.parse_san(san_move))
    return " ".join(parts)


def _build_board_from_seed_and_moves(seed_fen: str, move_sequence: tuple[str, ...]) -> tuple[chess.Board, chess.Move | None]:
    board = chess.Board(seed_fen)
    last_move = None
    for san_move in move_sequence:
        last_move = board.parse_san(san_move)
        board.push(last_move)
    return board, last_move


def _sync_opening_move_text(move_sequence: tuple[str, ...], seed_fen: str = "") -> str:
    if seed_fen:
        move_text = _format_position_label_from_board(chess.Board(seed_fen), move_sequence)
        sync_key = (seed_fen, *move_sequence)
    else:
        move_text = format_position_label(move_sequence)
        sync_key = move_sequence

    if st.session_state.get("opening_move_text_synced_sequence") != sync_key:
        st.session_state["opening_move_text"] = move_text
        st.session_state["opening_move_text_synced_sequence"] = sync_key
    return move_text


def _render_missing_eco_editor(review_df: pd.DataFrame) -> None:
    st.subheader("Batch ECO editor")
    status_message = st.session_state.pop("eco_editor_status", "")
    if status_message:
        st.success(status_message)

    if not DEFAULT_PGN_PATH.exists():
        st.warning(f"PGN source not found: {DEFAULT_PGN_PATH}")
        return

    try:
        source_session = _load_or_get_pgn_session()
    except OSError as exc:
        st.error(f"Could not load PGN source: {exc}")
        return

    pending_updates = _get_pending_eco_updates()
    eco_by_game_number = get_eco_by_game_number(source_session)

    action_columns = st.columns([1.3, 1.5, 1.5, 3.7])
    if action_columns[0].button("Reload source", key="reload_eco_source"):
        st.session_state["pgn_source_session"] = load_pgn_source_session(DEFAULT_PGN_PATH)
        source_session = st.session_state["pgn_source_session"]
        eco_by_game_number = get_eco_by_game_number(source_session)
        st.rerun()

    save_disabled_help = None
    if not APP_CONFIG.allow_pgn_writes:
        save_disabled_help = "PGN write-back is disabled in the current app mode."
    if action_columns[1].button(
        "Save ECOs to PGN",
        key="save_eco_source",
        disabled=not APP_CONFIG.allow_pgn_writes,
        help=save_disabled_help,
    ):
        if not pending_updates:
            st.info("No staged ECO updates to save.")
        else:
            try:
                updated_session = save_eco_updates(source_session, pending_updates)
            except (OSError, RuntimeError, ValueError) as exc:
                st.error(str(exc))
            else:
                st.session_state["pgn_source_session"] = updated_session
                st.session_state["pending_eco_updates"] = {}
                st.session_state["eco_editor_status"] = (
                    f"Saved {len(pending_updates)} ECO update(s) to {DEFAULT_PGN_PATH}. "
                    "Rebuild the database when ready."
                )
                st.rerun()

    rebuild_disabled_help = None
    if not APP_CONFIG.allow_pgn_writes:
        rebuild_disabled_help = "Database rebuild is disabled in the current app mode."
    if action_columns[2].button(
        "Rebuild database",
        key="rebuild_database_from_source",
        disabled=not APP_CONFIG.allow_pgn_writes,
        help=rebuild_disabled_help,
    ):
        progress_container = st.container()
        progress_text = progress_container.empty()
        progress_bar = progress_container.progress(0.0)

        def render_import_progress(parsed_games: int, total_games: int | None, elapsed_seconds: float) -> None:
            if total_games:
                progress_bar.progress(min(parsed_games / total_games, 1.0))
                progress_text.caption(
                    f"Parsed {parsed_games:,}/{total_games:,} games in {elapsed_seconds:.1f}s..."
                )
            else:
                progress_bar.progress(0.0)
                progress_text.caption(f"Parsed {parsed_games:,} games in {elapsed_seconds:.1f}s...")

        def render_import_status(message: str) -> None:
            progress_text.caption(message)

        try:
            imported_games = import_archive(
                DEFAULT_PGN_PATH,
                DEFAULT_DB_PATH,
                progress_callback=render_import_progress,
                status_callback=render_import_status,
            )
        except Exception as exc:  # pragma: no cover - surfaced directly in UI
            progress_bar.empty()
            st.error(f"Rebuild failed: {exc}")
        else:
            progress_bar.progress(1.0)
            st.session_state["pgn_source_session"] = load_pgn_source_session(DEFAULT_PGN_PATH)
            st.session_state["eco_editor_status"] = f"Rebuilt the database from source with {imported_games:,} game(s)."
            st.rerun()

    action_columns[3].caption(
        f"Staged ECO updates: {len(pending_updates)}. "
        "Saving updates the source PGN only. Rebuild the database separately when you want the queue refreshed."
    )
    if not APP_CONFIG.allow_pgn_writes:
        st.info("PGN write-back is disabled in the current app mode.")

    editor_df = review_df.copy()
    editor_df["source_eco"] = editor_df["game_number"].map(eco_by_game_number).fillna("")
    editor_df["new_eco"] = [
        pending_updates.get(int(game_number), str(source_eco or "").strip())
        for game_number, source_eco in zip(editor_df["game_number"], editor_df["source_eco"], strict=False)
    ]

    edited_df = st.data_editor(
        editor_df[["game_number", "source_line", "date", "white", "black", "result", "source_eco", "new_eco"]],
        use_container_width=True,
        hide_index=True,
        disabled=["game_number", "source_line", "date", "white", "black", "result", "source_eco"],
        column_config={
            "game_number": st.column_config.NumberColumn("Game Number", format="%d"),
            "source_line": st.column_config.NumberColumn("Source Line", format="%d"),
            "date": "Date",
            "white": "White",
            "black": "Black",
            "result": "Result",
            "source_eco": "Source ECO",
            "new_eco": st.column_config.TextColumn("New ECO"),
        },
        key="missing_eco_editor",
    )

    next_updates: dict[int, str] = {}
    validation_errors: list[str] = []
    for row in edited_df.itertuples(index=False):
        raw_value = str(row.new_eco or "").strip()
        if not raw_value:
            continue
        try:
            next_updates[int(row.game_number)] = validate_eco(raw_value)
        except ValueError:
            validation_errors.append(f"Game {int(row.game_number)}: `{raw_value}` is not a valid ECO.")

    st.session_state["pending_eco_updates"] = next_updates
    if validation_errors:
        st.error(" ".join(validation_errors[:10]))
    elif next_updates:
        st.caption(f"{len(next_updates)} ECO update(s) currently staged.")

    if not review_df.empty:
        source_only_games = int((editor_df["source_eco"].fillna("").str.strip() != "").sum())
        if source_only_games:
            st.info(
                f"{source_only_games} game(s) in this queue already have an ECO in `{DEFAULT_PGN_PATH}` but still appear here "
                "because the database has not been rebuilt yet."
            )


_GAME_TABLE_COLUMN_CONFIG = {
    "game_number": st.column_config.NumberColumn("game_no", width="small"),
    "source_line": st.column_config.NumberColumn("source_line", width="small"),
}


def _execute_deletion(connection, game_ids: list[int], game_numbers: list[int]) -> None:
    n = len(game_ids)
    delete_games(connection, game_ids)

    if DEFAULT_PGN_PATH.exists() and APP_CONFIG.allow_pgn_writes:
        try:
            source_session = _load_or_get_pgn_session()
            new_session, renumber_updates = delete_games_from_pgn(source_session, set(game_numbers))
            st.session_state["pgn_source_session"] = new_session
            renumber_games(connection, renumber_updates)
            st.session_state["review_delete_status"] = f"Deleted {n} game(s). PGN and database updated."
        except (OSError, RuntimeError) as exc:
            st.session_state["review_delete_status"] = (
                f"Deleted {n} game(s) from the database, but PGN update failed: {exc}"
            )
    else:
        st.session_state["review_delete_status"] = f"Deleted {n} game(s) from the database."

    st.cache_data.clear()


def _render_review_games_with_deletion(connection, review_df: pd.DataFrame, review_type: str) -> None:
    status = st.session_state.pop("review_delete_status", "")
    if status:
        st.success(status)

    pending_delete = st.session_state.get("review_pending_delete")
    if pending_delete is not None and pending_delete.get("review_type") != review_type:
        st.session_state.pop("review_pending_delete")
        pending_delete = None

    export_columns = st.columns([1, 1, 6])
    export_columns[0].download_button(
        "Export CSV",
        data=review_df.drop(columns=["id"]).to_csv(index=False),
        file_name="games_export.csv",
        mime="text/csv",
    )
    export_columns[1].download_button(
        "Export PGN",
        data=load_pgn_export(connection, review_df["id"].tolist()),
        file_name="games_export.pgn",
        mime="application/x-chess-pgn",
    )

    if pending_delete is not None:
        n = len(pending_delete["ids"])
        st.warning(f"Permanently delete {n} game(s)? This will update the PGN source and cannot be undone.")
        confirm_col, cancel_col, _ = st.columns([1, 1, 4])
        if confirm_col.button("Confirm delete", key="confirm_delete_btn"):
            _execute_deletion(connection, pending_delete["ids"], pending_delete["game_numbers"])
            st.session_state.pop("review_pending_delete")
            st.rerun()
        if cancel_col.button("Cancel", key="cancel_delete_btn"):
            st.session_state.pop("review_pending_delete")
            st.rerun()
        return

    if review_df.empty:
        st.info(f"No games are currently in the `{review_type}` queue.")
        return

    display_df = review_df.drop(columns=["id"])
    event = st.dataframe(
        display_df,
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="multi-row",
        column_config=_GAME_TABLE_COLUMN_CONFIG,
        key="review_game_table",
    )
    selected_rows = event.selection.rows

    if selected_rows:
        selected_ids = [int(review_df.iloc[i]["id"]) for i in selected_rows]
        selected_game_numbers = [int(review_df.iloc[i]["game_number"]) for i in selected_rows]
        n = len(selected_ids)
        delete_disabled = not APP_CONFIG.allow_pgn_writes
        delete_help = "PGN write-back is disabled in the current app mode." if delete_disabled else None
        if st.button(
            f"Delete {n} selected game(s)",
            key="delete_selected_btn",
            disabled=delete_disabled,
            help=delete_help,
        ):
            st.session_state["review_pending_delete"] = {
                "ids": selected_ids,
                "game_numbers": selected_game_numbers,
                "review_type": review_type,
            }
            st.rerun()

    if len(selected_rows) == 1:
        game_id = int(review_df.iloc[selected_rows[0]]["id"])
        selected_game = load_game_by_id(connection, game_id)
        if selected_game is not None:
            render_game_with_board(dict(selected_game))


def render_opening_explorer(connection) -> None:
    if st.session_state.pop("clear_opening_seed_fen", False):
        st.session_state["opening_seed_fen"] = ""

    with st.sidebar:
        st.header("Filters")
        if "player_filter" not in st.session_state:
            st.session_state["player_filter"] = "peletis"
        player = st.text_input("Player", key="player_filter")
        st.caption("Use % as a wildcard")
        color = st.selectbox("Colour", ["Any", "White", "Black"])
        result = st.selectbox("Result", ["Any", "1-0", "0-1", "1/2-1/2", "*"])
        opening = st.text_input("Opening")
        st.caption("ECO code (e.g. C65) or part of an opening name")
        limit = st.slider("Max rows", min_value=25, max_value=500, value=200, step=25)
        st.header("Position")
        seed_fen_text = st.text_area(
            "FEN",
            value=st.session_state.get("opening_seed_fen", ""),
            key="opening_seed_fen",
            height=68,
            placeholder="Optional: paste a FEN to start from that position",
        ).strip()

    if player.strip():
        title = f"Games of {player.strip()}"
        if color != "Any":
            title += f" as {color}"
        if opening.strip():
            title += f" \u2014 {opening.strip()}"
    else:
        title = "Opening Explorer"
    st.title(title)

    active_seed_fen = ""
    seed_fen_error = ""
    if seed_fen_text:
        try:
            active_seed_fen = chess.Board(seed_fen_text).fen()
        except ValueError as exc:
            seed_fen_error = str(exc)

    if active_seed_fen:
        if st.session_state.get("opening_seed_move_sequence_fen") != active_seed_fen:
            st.session_state["opening_seed_move_sequence"] = []
            st.session_state["opening_seed_move_sequence_fen"] = active_seed_fen
        move_sequence = tuple(st.session_state.get("opening_seed_move_sequence", []))
    else:
        move_sequence = tuple(st.session_state["move_sequence"])

    current_move_text = _sync_opening_move_text(move_sequence, active_seed_fen)

    entered_move_text = st.session_state.get("opening_move_text", current_move_text)
    move_text_error = ""
    if entered_move_text != current_move_text:
        try:
            if active_seed_fen:
                move_sequence = _parse_move_text_from_fen(active_seed_fen, entered_move_text)
            else:
                move_sequence = parse_move_text(entered_move_text)
        except ValueError as exc:
            move_text_error = str(exc)
        else:
            if active_seed_fen:
                st.session_state["opening_seed_move_sequence"] = list(move_sequence)
                st.session_state["opening_seed_move_sequence_fen"] = active_seed_fen
            else:
                st.session_state["move_sequence"] = list(move_sequence)
            st.session_state["opening_move_text_synced_sequence"] = (
                (active_seed_fen, *move_sequence) if active_seed_fen else move_sequence
            )

    db_version = _get_db_version_token()
    position_label = format_position_label(move_sequence)
    critical_counts = _load_quality_counts_cached(db_version, PLAYER_USERNAMES)
    active_critical = {label: value for label, value in critical_counts.items() if value > 0}
    resolved_player_aliases = resolve_player_aliases(player)

    if active_critical:
        warning_text = ", ".join(f"{label}: {value:,}" for label, value in active_critical.items())
        st.warning(f"Critical issues need review: {warning_text}")

    if resolved_player_aliases["expanded"]:
        alias_text = ", ".join(resolved_player_aliases["display_aliases"])
        st.info(f"Player aliases: {resolved_player_aliases['canonical_name']} -> {alias_text}")

    if seed_fen_error:
        st.warning(f"Invalid FEN: {seed_fen_error}")

    if not active_seed_fen:
        summary_position_key = build_position_history(move_sequence)[-1]
        position_summary_df = _load_player_summary_by_position_cached(
            db_version,
            summary_position_key,
            PLAYER_USERNAMES,
            position_label,
            player,
            color,
            result,
            opening,
        )
        render_player_summary(position_summary_df)
        if color == "Any":
            st.markdown("<div style='height: 0.8rem;'></div>", unsafe_allow_html=True)
            render_overall_record(position_summary_df)
        st.markdown("<div style='height: 1.8rem;'></div>", unsafe_allow_html=True)

    move_side = "total" if color == "Any" else color.lower()
    board_column, left_gap_column, controls_column, right_gap_column, moves_column = st.columns([1.28, 0.08, 0.22, 0.08, 1.0])
    current_fen = ""
    current_ply_index = len(move_sequence)

    with board_column:
        try:
            if active_seed_fen:
                board, last_move = _build_board_from_seed_and_moves(active_seed_fen, move_sequence)
            else:
                board, last_move = build_board_from_san_sequence(move_sequence)
        except ValueError as exc:
            warning_prefix = "Could not render board for the seeded continuation" if active_seed_fen else "Could not render board for the current move path"
            st.warning(f"{warning_prefix}: {exc}")
        else:
            current_fen = board.fen()
            current_ply_index = board.ply()
            render_board(board, last_move=last_move, size=520)

    if current_fen:
        if active_seed_fen:
            board_opening = _load_latest_opening_for_seed_and_moves_cached(db_version, active_seed_fen, move_sequence)
        else:
            board_opening = _load_latest_opening_for_move_sequence_cached(db_version, move_sequence)
        if active_seed_fen:
            st.markdown(
                """
                <div style="
                    background:#e8f3fb;
                    border:1px solid #c7dceb;
                    border-radius:0.6rem;
                    padding:0.45rem 0.7rem 0.3rem 0.7rem;
                    margin:0.15rem 0 0.35rem 0;
                ">
                    <div style="color:#b33a3a; font-size:0.95rem; font-weight:600;">FEN mode</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button("Exit FEN mode", key="exit_fen_mode", use_container_width=False):
                st.session_state["clear_opening_seed_fen"] = True
                st.session_state["opening_seed_move_sequence"] = []
                st.session_state["opening_seed_move_sequence_fen"] = None
                st.session_state["opening_move_text_synced_sequence"] = None
                st.rerun()
        _render_opening_label(board_opening)
        _render_position_note(current_fen, db_version)

    with controls_column:
        st.markdown("<div style='height: 0.65rem;'></div>", unsafe_allow_html=True)
        if st.button("↻", key="rotate_opening_board", help="Rotate board", use_container_width=True):
            st.session_state["board_orientation"] = (
                "Black" if st.session_state["board_orientation"] == "White" else "White"
            )
            st.rerun()
        if st.button("Back", key="opening_back", disabled=not move_sequence, use_container_width=True):
            if active_seed_fen:
                st.session_state["opening_seed_move_sequence"] = st.session_state["opening_seed_move_sequence"][:-1]
            else:
                st.session_state["move_sequence"] = st.session_state["move_sequence"][:-1]
            st.rerun()
        if st.button("Reset", key="opening_reset", disabled=not move_sequence, use_container_width=True):
            if active_seed_fen:
                st.session_state["opening_seed_move_sequence"] = []
            else:
                st.session_state["move_sequence"] = []
            st.rerun()

    with moves_column:
        with st.container(height=540):
            if current_fen:
                move_summary_df = _load_move_summary_by_position_cached(
                    db_version,
                    current_fen,
                    PLAYER_USERNAMES,
                    move_side,
                    player,
                    color,
                    result,
                    opening,
                )
                move_evaluations = _load_move_evaluations_by_position_cached(db_version, current_fen)
                move_notes = _load_move_notes_by_position_cached(db_version, current_fen)
            else:
                move_summary_df = pd.DataFrame(columns=["move", "games", "white", "draw", "black"])
                move_evaluations = {}
                move_notes = {}

            selected_move = render_clickable_move_summary(
                move_summary_df,
                ply_index=current_ply_index,
                key_prefix=f"position_move_{current_ply_index}_{color}_{player}_{result}_{opening}_{active_seed_fen}",
                show_move_prefix=False,
                evaluations=move_evaluations,
                notes=move_notes,
            )

        if not move_summary_df.empty:
            position_key = normalize_fen(current_fen)
            with st.expander("Edit move evaluations and notes"):
                for row in move_summary_df.itertuples(index=False):
                    move_san = str(row.move)
                    eval_key = f"move_eval_{position_key}_{move_san}"
                    note_key = f"move_note_{position_key}_{move_san}"
                    if eval_key not in st.session_state:
                        st.session_state[eval_key] = move_evaluations.get(move_san, "")
                    if note_key not in st.session_state:
                        st.session_state[note_key] = move_notes.get(move_san, "")
                    st.text_input(
                        move_san,
                        key=eval_key,
                        on_change=_on_move_evaluation_change,
                        args=(position_key, move_san, eval_key),
                    )
                    st.text_area(
                        f"{move_san} notes",
                        key=note_key,
                        height=68,
                        label_visibility="collapsed",
                        placeholder=f"Notes for {move_san}",
                        on_change=_on_move_note_change,
                        args=(position_key, move_san, note_key),
                    )
    entered_move_text = st.text_input(
        "Current line",
        value=st.session_state.get("opening_move_text", current_move_text),
        key="opening_move_text",
        label_visibility="visible",
        placeholder="Enter moves and press Enter",
    )
    if move_text_error:
        st.warning(move_text_error)
    if selected_move is not None:
        if active_seed_fen:
            st.session_state["opening_seed_move_sequence"] = [*move_sequence, selected_move]
            st.session_state["opening_seed_move_sequence_fen"] = active_seed_fen
        else:
            st.session_state["move_sequence"] = [*move_sequence, selected_move]
        st.rerun()

    if current_fen:
        games_df = _load_games_by_position_cached(
            db_version,
            current_fen,
            player,
            color,
            result,
            opening,
            PLAYER_USERNAMES,
            limit,
        )
    else:
        games_df = pd.DataFrame(
            columns=[
                "id",
                "game_number",
                "ply",
                "source_line",
                "date",
                "white",
                "black",
                "result",
                "eco",
                "white_elo",
                "black_elo",
                "event",
                "site",
            ]
        )

    st.subheader("Recent games")
    render_game_list_and_detail(connection, games_df)


def render_game_list_and_detail(connection, games_df: pd.DataFrame) -> None:
    export_columns = st.columns([1, 1, 6])
    export_columns[0].download_button(
        "Export CSV",
        data=games_df.drop(columns=["id"]).to_csv(index=False),
        file_name="games_export.csv",
        mime="text/csv",
    )
    export_columns[1].download_button(
        "Export PGN",
        data=load_pgn_export(connection, games_df["id"].tolist()),
        file_name="games_export.pgn",
        mime="application/x-chess-pgn",
    )

    if games_df.empty:
        st.info("No games matched the current filters.")
        return

    display_df = games_df.drop(columns=["id"])
    event = st.dataframe(display_df, use_container_width=True, hide_index=True, on_select="rerun", selection_mode="single-row", column_config=_GAME_TABLE_COLUMN_CONFIG)
    selected_rows = event.selection.rows
    if selected_rows:
        game_id = int(games_df.iloc[selected_rows[0]]["id"])
        selected_game = load_game_by_id(connection, game_id)
        if selected_game is not None:
            render_game_with_board(dict(selected_game))


def render_data_review(connection) -> None:
    data_quality_counts = load_quality_counts(connection, PLAYER_USERNAMES)
    queue_options = sorted(["Missing date", "Missing ECO", "Duplicate games", "Short games", "Missing moves", "Not my game", "Whitelisted games"])

    with st.sidebar:
        st.header("Data review")
        review_type = st.selectbox("Queue", queue_options, index=queue_options.index("Short games"), key="data_review_queue")
        limit = st.slider("Max rows", min_value=25, max_value=500, value=200, step=25, key="data_review_limit")
        if review_type == "Short games":
            short_game_ply = st.number_input("Max ply", min_value=1, max_value=20, value=3, step=1)
        else:
            short_game_ply = 3
        if APP_CONFIG.allow_pgn_writes:
            st.divider()
            if st.button("Rebuild database", key="rebuild_db"):
                st.session_state["rebuilding_db"] = True
                st.rerun()
            st.caption(f"Rebuilds from `{DEFAULT_PGN_PATH.name}`")

    data_review_counts = load_data_review_counts(connection, short_game_ply=short_game_ply)
    data_review_counts[f"Short games ({short_game_ply} ply)"] = data_review_counts.pop("Short games")

    st.subheader("Critical issues")
    render_quality_summary(data_quality_counts)

    st.subheader("Data quality")
    render_quality_summary(data_review_counts, neutral_labels={"Whitelisted games"})

    review_df = load_data_review_games(connection, review_type=review_type, limit=limit, short_game_ply=short_game_ply, usernames=PLAYER_USERNAMES)
    st.markdown(f"**{review_type} games**")
    if review_type == "Missing ECO" and not review_df.empty:
        _render_missing_eco_editor(review_df)
    _render_review_games_with_deletion(connection, review_df, review_type)

    alias_df = load_alias_table()
    if not alias_df.empty:
        st.subheader("Aliases")
        st.dataframe(alias_df, use_container_width=True, hide_index=True)


def main() -> None:
    st.set_page_config(page_title="Opening Explorer", layout="wide")
    st.markdown(
        """
        <style>
        h1 {
            text-align: center;
        }
        div.stButton > button {
            background: #e4f0e2;
            border: 1px solid #b7cfb3;
            border-radius: 0.45rem;
            color: #223222;
            font-size: 0.95rem;
            font-weight: 500;
            line-height: 1.15;
            min-height: 2rem;
            padding: 0.2rem 0.65rem;
            white-space: nowrap;
        }
        div.stButton > button:hover {
            background: #d5e7d2;
            border-color: #9fbe9a;
            color: #182618;
        }
        div.stButton > button[kind="secondary"] {
            background: #eef3e3;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    if "move_sequence" not in st.session_state:
        st.session_state["move_sequence"] = []
    if "board_orientation" not in st.session_state:
        st.session_state["board_orientation"] = "White"

    with st.sidebar:
        pages = ["Opening explorer", "Data review"]
        if APP_CONFIG.mode != "public":
            pages.append("Puzzles")
        page = st.radio("Page", pages)
        st.caption("Best experienced on desktop — not optimised for mobile.")

    if page == "Puzzles":
        render_puzzles_page()
        return

    if page == "Data review":
        st.title("Data review")
    st.caption(f"Mode: `{APP_CONFIG.mode}` | PGN: `{DEFAULT_PGN_PATH}` | DB: `{DEFAULT_DB_PATH}`")

    if st.session_state.pop("rebuilding_db", False) and APP_CONFIG.allow_pgn_writes:
        if not DEFAULT_PGN_PATH.exists():
            st.error(f"PGN file not found: {DEFAULT_PGN_PATH}")
            st.stop()
        with st.status(f"Rebuilding from {DEFAULT_PGN_PATH.name}...", expanded=True) as status:
            progress_bar = st.progress(0.0)

            def _on_rebuild_progress(parsed: int, total: int | None, elapsed: float) -> None:
                if total:
                    progress_bar.progress(min(parsed / total, 1.0), text=f"{parsed:,} / {total:,} games ({elapsed:.0f}s)")

            n = import_archive(DEFAULT_PGN_PATH, DEFAULT_DB_PATH, progress_callback=_on_rebuild_progress)
            status.update(label=f"Done — {n:,} games imported.", state="complete")
        st.session_state["rebuild_complete"] = f"Database rebuilt — {n:,} games imported from {DEFAULT_PGN_PATH.name}."
        st.cache_data.clear()
        st.rerun()

    if msg := st.session_state.pop("rebuild_complete", None):
        st.success(msg)

    db_exists = DEFAULT_DB_PATH.exists()

    with get_connection(DEFAULT_DB_PATH) as connection:
        initialize_database(connection)

        if not db_exists:
            st.warning("No database found yet. Run `python import_pgn.py` first.")
            return

        if not database_has_required_schema(connection):
            st.warning(
                f"The database was built with an older schema. Run `python import_pgn.py --pgn {DEFAULT_PGN_PATH}` to rebuild it."
            )
            return

        if page == "Opening explorer":
            render_opening_explorer(connection)
        else:
            render_data_review(connection)


if __name__ == "__main__":
    main()
