"""
views/history.py — every answer the student has had marked.
===========================================================

Reads saved attempts with database.list_attempts() and redraws any of them
with the SAME render_report() used straight after marking, so old feedback
looks exactly like new feedback. Filters (board, grade, search) make long
histories easy to navigate, and the table is clickable: choosing a row opens
that answer's feedback.

    dashboard "Open" button ──► sets st.session_state.history_selected ──► this page opens it
"""

import pandas as pd
import streamlit as st

import database
from views.results import render_report
from views.shared import board_label, current_user, go, score_verdict
from views.theme import empty_state, page_header


def page() -> None:
    user = current_user()
    page_header("My answers & feedback", "Every answer you've had marked, with its full feedback. Click a row to "
                "open it.", eyebrow="Assessment")
    attempts = database.list_attempts(user.id)
    if not attempts:
        with st.container(border=True):
            empty_state("history_edu", "No marked answers yet",
                        "Mark your first answer and its feedback will be saved here, ready to review any time.")
        if st.button("Mark my first answer", type="primary", icon=":material/rate_review:"):
            go("mark")
        return

    # --- Filters -------------------------------------------------------------
    c1, c2, c3 = st.columns([2, 2, 3])
    boards = sorted({a.board for a in attempts})
    board = c1.selectbox("Exam board", [None] + boards, format_func=lambda b: "All boards" if b is None else board_label(b))
    grades = sorted({a.grade for a in attempts})
    grade = c2.selectbox("Grade", [None] + grades, format_func=lambda g: "All grades" if g is None else f"Grade {g}")
    search = c3.text_input("Search questions", placeholder="e.g. labour turnover", icon=":material/search:")
    # A topic chosen on the dashboard ("See those answers") narrows the list
    # to answers that flagged it; the chip's × removes the filter.
    topic = st.session_state.get("history_topic")
    if topic:
        if not st.pills("Topic filter", [topic], default=topic, key="history_topic_chip",
                        format_func=lambda t: f"Topic: {t}  ✕", label_visibility="collapsed"):
            del st.session_state["history_topic"]
            st.session_state.pop("history_topic_chip", None)
            st.rerun()
    shown = [a for a in attempts
             if (board is None or a.board == board) and (grade is None or a.grade == grade)
             and search.lower() in (a.question + " " + a.matched_source).lower()
             and (not topic or topic.strip().lower() in {t.strip().lower() for t in a.report.topics_to_study})]
    if not shown:
        st.info("No answers match these filters.")
        return

    # --- Pick one: click a row in the table -------------------------------------
    ids = [a.id for a in shown]
    by_id = {a.id: a for a in shown}
    if "history_selected" in st.session_state:  # set by the dashboard's "Open"
        st.session_state.history_current = st.session_state.pop("history_selected")
        st.session_state.history_table_version = st.session_state.get("history_table_version", 0) + 1
    table = pd.DataFrame({
        "Date": [a.created_at for a in shown],
        "Question": [a.question for a in shown],
        "Marks": [f"{a.marks_awarded}/{a.marks_available}" for a in shown],
        "Score": [round(a.percent * 100) for a in shown],
        "Board": [board_label(a.board) for a in shown],
        "Grade": [a.grade for a in shown],
    })
    # The key changes with the filters, so an old row selection never points
    # at the wrong answer after the list changes.
    table_key = (f"history_table_{st.session_state.get('history_table_version', 0)}_"
                 f"{board}_{grade}_{search}_{topic}")
    event = st.dataframe(
        table, key=table_key, on_select="rerun", selection_mode="single-row", hide_index=True,
        height=min(38 + 35 * len(shown), 300), width="stretch",
        column_config={
            "Date": st.column_config.DatetimeColumn("Date", format="D MMM YYYY", width="small"),
            "Question": st.column_config.TextColumn("Question", width="large"),
            "Marks": st.column_config.TextColumn("Marks", width="small"),
            "Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%d%%",
                                                     width="small"),
            "Grade": st.column_config.NumberColumn("Grade", format="%d", width="small"),
        },
    )
    st.caption(f"{len(shown)} answer(s), newest first. Click a row to open its feedback; click a column "
               "heading to sort.")
    rows = event.selection.rows
    if rows and rows[0] < len(ids):
        st.session_state.history_current = ids[rows[0]]
    chosen_id = st.session_state.get("history_current")
    if chosen_id not in by_id:
        chosen_id = ids[0]
    attempt = by_id[chosen_id]

    st.markdown(f"{score_verdict(attempt.percent)} &nbsp; {board_label(attempt.board)} · Grade {attempt.grade} · "
                f"marked {attempt.created_at:%d %b %Y at %H:%M} (UTC)", unsafe_allow_html=True)
    with st.expander("Your answer", icon=":material/article:"):
        st.write(attempt.answer)
    render_report(attempt.report, attempt.sources)

    st.divider()
    a, b, _ = st.columns([1, 1, 2])
    if a.button("Try this question again", help="Opens the marker with this question filled in",
                icon=":material/replay:", width="stretch"):
        st.session_state.update(step="answer", question=attempt.question, answer=attempt.answer,
                                board=attempt.board, grade=attempt.grade)
        for widget_key in ("question_input", "answer_input"):
            st.session_state.pop(widget_key, None)
        go("mark")
    if b.button("Delete this answer", icon=":material/delete:", width="stretch"):
        confirm_delete(user.id, attempt.id)


@st.dialog("Delete this answer?")
def confirm_delete(user_id: int, attempt_id: int) -> None:
    """A pop-up window asks before anything is deleted."""
    st.write("This removes it from your history and dashboard. It can't be undone.")
    a, b = st.columns(2)
    if a.button("Yes, delete it", type="primary", icon=":material/delete:", width="stretch"):
        database.delete_attempt(user_id, attempt_id)
        st.toast("Answer deleted.", icon=":material/delete:")
        st.rerun()
    if b.button("Cancel", width="stretch"):
        st.rerun()
