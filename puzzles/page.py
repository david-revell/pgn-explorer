"""The Puzzles page. app.py only calls render_puzzles_page()."""
from __future__ import annotations

import random

import chess
import chess.svg
import streamlit as st
import streamlit.components.v1 as components

from puzzles import store
from puzzles.lichess import fetch_game, parse_url

_CURRENT_KEY = "puzzle_current_id"
_REVEALED_KEY = "puzzle_revealed"


def _draw_board(fen: str, orientation: str, size: int = 480) -> None:
    board = chess.Board(fen)
    colour = chess.WHITE if orientation == "white" else chess.BLACK
    svg = chess.svg.board(board=board, size=size, orientation=colour)
    components.html(f"<div style='display:flex; justify-content:center;'>{svg}</div>", height=size + 20)


def _analysis_url(fen: str, orientation: str) -> str:
    return f"https://lichess.org/analysis/{fen.replace(' ', '_')}?color={orientation}"


def _pick_random(connection, tags: tuple[str, ...]) -> None:
    ids = store.list_puzzle_ids(connection, tags)
    st.session_state[_CURRENT_KEY] = random.choice(ids) if ids else None
    st.session_state[_REVEALED_KEY] = False


def _render_add_form(connection) -> None:
    with st.expander("Add puzzle"):
        url = st.text_input("Lichess link", key="puzzle_add_url", placeholder="https://lichess.org/abcd1234/white#31")
        solution = st.text_area("Solution", key="puzzle_add_solution", height=80)
        new_tags = st.multiselect(
            "Tags", store.tags_in_use(connection), key="puzzle_add_tags", accept_new_options=True,
            placeholder="Choose or type a new tag",
        )
        if st.button("Add", key="puzzle_add_button"):
            try:
                game_id, orientation, ply = parse_url(url)
            except ValueError as exc:
                st.error(str(exc))
                return
            existing_id = store.find_puzzle_id(connection, game_id, ply)
            if existing_id:
                st.warning("Not added: that game and move number is already a puzzle. " + store.get_puzzle(connection, existing_id)["meta"])
                return
            try:
                fen, meta = fetch_game(game_id, ply)
            except Exception as exc:
                st.error(str(exc))
                return
            same_position = store.same_position_puzzle(connection, fen)
            if same_position:
                st.warning(
                    f"Not added: this position is already a puzzle (from game {same_position['game_id']}, "
                    f"move {same_position['ply']}). {same_position['meta']}"
                )
                return
            other_from_game = store.count_from_game(connection, game_id)
            store.add_puzzle(
                connection, lichess_url=url.strip(), game_id=game_id, orientation=orientation,
                ply=ply, fen=fen, solution=solution.strip(), meta=meta,
            )
            store.set_tags(connection, store.find_puzzle_id(connection, game_id, ply), new_tags)
            st.success("Puzzle added.")
            if other_from_game:
                st.info(f"{other_from_game} other puzzle(s) from this game are already stored.")


def _render_attempts(connection, puzzle_id: int) -> None:
    attempts, successes = store.attempt_summary(connection, puzzle_id)
    if attempts:
        st.markdown(f"Attempts **{attempts}** · Successes **{successes}** ({round(100 * successes / attempts)}%)")
    else:
        st.markdown("Not attempted yet.")
    success_column, fail_column, undo_column = st.columns(3)
    if success_column.button("Success", key=f"puzzle_success_{puzzle_id}", use_container_width=True):
        store.record_attempt(connection, puzzle_id, True)
        st.rerun()
    if fail_column.button("Fail", key=f"puzzle_fail_{puzzle_id}", use_container_width=True):
        store.record_attempt(connection, puzzle_id, False)
        st.rerun()
    if undo_column.button("Undo last", key=f"puzzle_undo_{puzzle_id}", disabled=not attempts, use_container_width=True):
        store.undo_last_attempt(connection, puzzle_id)
        st.rerun()


def render_puzzles_page() -> None:
    st.title("Puzzles")
    with store.connect() as connection:
        with st.sidebar:
            st.header("Puzzles")
            counts = store.tag_counts(connection)
            untagged = store.untagged_count(connection)
            if untagged:
                counts = {store.UNTAGGED: untagged, **counts}
            chosen_tags: tuple[str, ...] = ()
            if counts:
                chosen_tags = tuple(
                    st.multiselect(
                        "Tags", list(counts), key="puzzle_tag_filter",
                        format_func=lambda tag: f"{'Untagged' if tag == store.UNTAGGED else tag} ({counts[tag]})",
                    )
                )
            if st.button("Random puzzle", key="puzzle_random", use_container_width=True):
                _pick_random(connection, chosen_tags)
                st.rerun()
            st.caption(f"{len(store.list_puzzle_ids(connection))} stored")

        _render_add_form(connection)

        current_id = st.session_state.get(_CURRENT_KEY)
        puzzle = store.get_puzzle(connection, current_id) if current_id else None
        if puzzle is None:
            st.info("Press Random puzzle in the sidebar.")
            return

        board = chess.Board(puzzle["fen"])
        side = "White" if board.turn == chess.WHITE else "Black"
        st.subheader(f"{side} to move")
        board_column, detail_column = st.columns([1.3, 1])
        with board_column:
            _draw_board(puzzle["fen"], puzzle["orientation"])
        with detail_column:
            st.link_button("Play on lichess analysis board", _analysis_url(puzzle["fen"], puzzle["orientation"]))
            if st.button("Show game", key="puzzle_show"):
                st.session_state[_REVEALED_KEY] = True
            if st.session_state.get(_REVEALED_KEY):
                st.markdown(puzzle["meta"] or "No game details stored.")
                st.markdown(f"[{puzzle['lichess_url']}]({puzzle['lichess_url']})")
            _render_attempts(connection, puzzle["id"])
            with st.expander("Solution"):
                edit_key = f"puzzle_editing_{puzzle['id']}"
                if st.session_state.get(edit_key):
                    solution_value = st.text_area(
                        "Solution", value=puzzle["solution"], height=140, key=f"puzzle_solution_{puzzle['id']}",
                        label_visibility="collapsed", placeholder="Type the solution here.",
                    )
                    tag_value = st.multiselect(
                        "Tags", sorted({*store.tags_in_use(connection), *store.get_tags(connection, puzzle["id"])}),
                        default=store.get_tags(connection, puzzle["id"]), key=f"puzzle_tags_{puzzle['id']}",
                        accept_new_options=True, placeholder="Choose or type a new tag",
                    )
                    if st.button("Save", key=f"puzzle_save_{puzzle['id']}"):
                        store.update_puzzle(connection, puzzle["id"], solution=solution_value)
                        store.set_tags(connection, puzzle["id"], tag_value)
                        st.session_state[edit_key] = False
                        st.rerun()
                else:
                    st.text(puzzle["solution"] or "No solution stored yet.")
                    puzzle_tags = store.get_tags(connection, puzzle["id"])
                    if puzzle_tags:
                        st.caption("Tags: " + ", ".join(puzzle_tags))
                    if st.button("Edit", key=f"puzzle_edit_{puzzle['id']}"):
                        st.session_state[edit_key] = True
                        st.rerun()
            if st.button("Delete this puzzle", key=f"puzzle_delete_{puzzle['id']}"):
                store.delete_puzzle(connection, puzzle["id"])
                st.session_state[_CURRENT_KEY] = None
                st.rerun()
