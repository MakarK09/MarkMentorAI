"""
views/landing.py — the public home page (what visitors see before logging in).
===============================================================================

A landing page answers three questions quickly: WHAT is this, HOW does it
work, and WHAT DO I DO NEXT (the "call to action" buttons). It is built from
plain Streamlit elements plus a small block of HTML/CSS for the banner at the
top ("hero"), because Streamlit has no built-in banner element.

The numbers in "What's inside" come from the live OKF catalogue, so they grow
automatically as teachers add documents.

    "Get started" / "Log in" buttons ─► st.session_state.account_choice ─► views/account.py
"""

import streamlit as st

from config import ASSESSMENT_OBJECTIVES
from views.shared import active_boards, board_label, coming_soon_boards, get_catalogue, go
from views.theme import feature_card, section, stat_band

# The banner is styled by the .hero rules in views/theme.py: white text on
# dark green (11.9:1 contrast) with a gold accent.
HERO = """
<div class="hero" role="banner">
  <div class="eyebrow">Cambridge International (CIE) Business · Grades 10–13</div>
  <h1>Know your mark <em>before</em> the examiner does.</h1>
  <p>Paste your answer and get it marked against the <strong>official mark schemes and examiner
  reports</strong> for your exam board. See exactly which marks you earned, which you missed,
  and how to reach full marks next time.</p>
</div>
"""


def call_to_action(key: str) -> None:
    a, b, _ = st.columns([1.1, 1, 3])
    if a.button("Get started, free", type="primary", key=f"signup_{key}", width="stretch",
                icon=":material/arrow_forward:"):
        st.session_state.account_choice = "Create account"
        go("account")
    if b.button("Log in", key=f"login_{key}", width="stretch"):
        st.session_state.account_choice = "Log in"
        go("account")


def page() -> None:
    st.html(HERO)
    call_to_action("top")

    # Live numbers from the OKF catalogue; they count up as the page opens.
    live = [d for d in get_catalogue().documents if d.board in active_boards()]
    stat_band([
        (sum(d.doc_type == "mark_schemes" for d in live), "Mark schemes"),
        (sum(d.doc_type == "past_papers" for d in live), "Past papers"),
        (len({d.grade for d in live}), "Grades covered"),
        (4, "Skills scored (AO1–AO4)"),
    ])

    # --- How it works ----------------------------------------------------------
    section("How it works", "Three steps from your answer to examiner-style feedback.")
    steps = [
        ("1", "Paste your answer", "Copy in the exam question and your answer, from homework, a mock or a past paper."),
        ("2", "Choose board & grade", "Pick your exam board and grade, so only the right mark schemes are used."),
        ("3", "Get examiner feedback", "Your mark with a full breakdown, missed marks, a model answer and what to revise."),
    ]
    for column, (number, title, text) in zip(st.columns(3), steps):
        with column.container(border=True):
            st.html(feature_card(number, title, text))

    # --- Features ----------------------------------------------------------------
    section("Everything you need to improve")
    features = [
        ("✓", "Mark breakdown", "Every mark you earned, with the words in your answer that earned it."),
        ("✗", "Missed marks explained", "What was missing, where, and what to add."),
        ("★", "Full-mark answers", "A suggested answer built from the mark scheme's own content."),
        ("AO", "AO1–AO4 skills", "Knowledge, Application, Analysis and Evaluation, each scored separately."),
        ("↗", "Progress dashboard", "Your scores over time, your weakest skill and the topics that keep coming up."),
        ("§", "Resource library", "Past papers and mark schemes for your grade and every grade before it."),
    ]
    for row in range(0, len(features), 3):
        for column, (icon, title, text) in zip(st.columns(3), features[row:row + 3]):
            with column.container(border=True):
                st.html(feature_card(icon, title, text))

    # --- Trust: only official documents -----------------------------------------
    section("Marked only from official documents")
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.write(
            "The marker never guesses. It first finds the mark scheme for your exact question, using only your exam "
            "board and your grade (and earlier grades). It then marks your answer **only** from that mark scheme and "
            "the examiner reports. If it can't find the right mark scheme, it tells you instead of making up a mark."
        )
        for code, (name, description) in ASSESSMENT_OBJECTIVES.items():
            st.markdown(f"- **{code} · {name}**: {description}")
    with right:
        with st.container(border=True):
            section("What's inside", small=True)
            catalogue = get_catalogue()
            counts = {}
            for d in catalogue.documents:
                counts.setdefault(d.board, {}).setdefault(d.doc_type, 0)
                counts[d.board][d.doc_type] += 1
            for board in active_boards():
                by_type = counts.get(board, {})
                st.markdown(f":material/check_circle: **{board_label(board)}**: "
                            + (", ".join(f"{n} {t.replace('_', ' ')}" for t, n in sorted(by_type.items()))
                               or "documents are being added"))
            for board in coming_soon_boards():
                st.markdown(f":material/schedule: **{board_label(board)}**: coming soon")

    st.divider()
    section("Ready to find out your mark?")
    call_to_action("bottom")
