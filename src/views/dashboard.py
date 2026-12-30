"""
views/dashboard.py — the student's home screen after logging in.
================================================================

THEORY (for beginners)
----------------------
A dashboard turns many saved results into a few useful signals. Every number
here is CALCULATED from the student's saved attempts (database.list_attempts):

    attempts ─► summary_stats()   how many answers, average score, recent trend
             ─► skill_totals()    AO1–AO4 marks earned ÷ marks available, added
                                  up over every answer: which skill is weakest?
             ─► topic_counts()    topics Claude flagged to revise, counted
                                  across answers: what keeps coming up?
             ─► progress chart    score per answer over time

Nothing is stored twice: the dashboard always recomputes from the attempts,
so it can never disagree with the History page.

LAYOUT (top to bottom)
    welcome banner + main actions ─► overview cards ─► getting-started
    checklist (ticks come from the profile and saved answers; hidden once
    complete) + quick actions ─► BUSINESS VOCABULARY (glossary, flashcards,
    quiz: views/vocabulary.py) ─► progress chart, skills, topics, recent
    activity (or an empty state that explains what will appear).
"""

from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
from typing import Dict, List, Tuple

import altair as alt
import pandas as pd
import streamlit as st

import database
from config import ASSESSMENT_OBJECTIVES
from glossary import terms_for
from views import vocabulary
from views.shared import (active_boards, board_label, current_user, get_catalogue, get_glossary, get_retriever, go,
                          score_verdict)
from views.theme import (GOLD, GOLD_TEXT, GREEN, card_head, checklist, empty_state, mini_bar, section,
                         stat_card)


def summary_stats(attempts: List[database.Attempt]) -> Dict[str, object]:
    percents = [a.percent for a in attempts]  # newest first
    recent, earlier = percents[:5], percents[5:10]
    return {
        "count": len(attempts),
        "average": sum(percents) / len(percents),
        "best": max(percents),
        "recent": sum(recent) / len(recent),
        # How the last 5 answers compare with the 5 before (None if not enough data).
        "trend": (sum(recent) / len(recent) - sum(earlier) / len(earlier)) if earlier else None,
    }


def skill_totals(attempts: List[database.Attempt]) -> Dict[str, Tuple[int, int]]:
    """AO code ─► (marks earned, marks available) summed over all attempts."""
    totals = {code: [0, 0] for code in ASSESSMENT_OBJECTIVES}
    for attempt in attempts:
        for fb in attempt.report.objective_feedback:
            totals[fb.objective][0] += fb.marks_awarded
            totals[fb.objective][1] += fb.marks_available
    return {code: (earned, available) for code, (earned, available) in totals.items()}


def topic_counts(attempts: List[database.Attempt], latest: int = 15) -> List[Tuple[str, int]]:
    """Topics to revise from the latest answers, most frequent first. Names are
    compared case-insensitively so 'Labour turnover' and 'labour turnover' merge."""
    counter: Counter = Counter()
    names: Dict[str, str] = {}
    for attempt in attempts[:latest]:
        for topic in attempt.report.topics_to_study:
            key = topic.strip().lower()
            names.setdefault(key, topic.strip())
            counter[key] += 1
    return [(names[key], n) for key, n in counter.most_common(8)]


def greeting() -> str:
    hour = datetime.now().hour
    return "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"


def available_mark_schemes(user: database.User) -> Tuple[int, str]:
    """How many readable mark schemes the marker can use for this student:
    their board + grade (and earlier grades), or every active board if their
    profile isn't set. Counted from the live catalogue, never estimated."""
    if user.board and user.grade:
        return len(get_retriever().mark_schemes(user.board, user.grade)), f"For Grade {user.grade} and earlier"
    boards = set(active_boards())
    n = sum(1 for d in get_catalogue().documents
            if d.board in boards and d.doc_type == "mark_schemes" and d.is_readable)
    return n, "Across all exam boards"


def getting_started(user: database.User, attempts: List[database.Attempt]) -> List[Tuple[bool, str, str, str]]:
    """(done, title, description, page to open). Every tick comes from saved
    data: the profile, and the answers in the database."""
    return [
        (bool(user.board and user.grade), "Set your exam board and grade",
         "They pre-fill the marking form and the library.", "profile"),
        (len(attempts) >= 1, "Mark your first answer",
         "Paste an answer and get examiner-style feedback in minutes.", "mark"),
        (len(attempts) >= 5, "Mark 5 answers",
         "Builds your skills profile and your list of topics to revise.", "mark"),
        (any(a.percent >= 0.7 for a in attempts), "Reach Strong (70%+) on an answer",
         "Use the feedback and the full-mark answer, then try again.", "mark"),
    ]


QUICK_ACTIONS = [
    ("rate_review", "Mark a new answer", "Get your mark and examiner feedback.", "mark", "Start marking"),
    ("history_edu", "My answers & feedback", "Review earlier feedback and try again.", "history", "Open my answers"),
    ("local_library", "Content library", "Past papers, mark schemes and reports.", "library", "Browse library"),
    ("cloud_upload", "Add content", "Upload new papers and mark schemes.", "add", "Add content"),
]


def page() -> None:
    user = current_user()
    attempts = database.list_attempts(user.id)
    first_name = user.display_name.split()[0]

    # --- 1. Welcome banner + the main actions ---------------------------------
    profile_bits = ([board_label(user.board), f"Grade {user.grade}"] if user.board and user.grade
                    else ["Set your exam board and grade in My profile"])
    streak = database.study_streak(user.id)   # also shown to friends (views/friends.py)
    if streak.current:
        profile_bits.append(f"🔥 {streak.current}-day study streak" + ("" if streak.today else " · study today to keep it"))
    banner, actions = st.columns([3, 1.15], vertical_alignment="center", gap="medium")
    banner.html(
        f'<div class="welcome" role="banner"><div class="hello">{greeting()}</div>'
        f"<h1>Welcome back, {escape(first_name)}</h1>"
        "<p>Mark an exam answer against the official mark scheme, see exactly where marks were won and lost, "
        "and track how your skills improve.</p>"
        f'<div class="meta">{"".join(f"<span>{escape(b)}</span>" for b in profile_bits)}</div></div>')
    with actions:
        if st.button("Mark an answer", type="primary", width="stretch", icon=":material/rate_review:",
                     key="dash_mark_top"):
            go("mark")
        if st.button("View my answers", width="stretch", icon=":material/history_edu:", key="dash_history_top",
                     disabled=not attempts, help=None if attempts else "Your marked answers will appear here."):
            go("history")

    # --- 2. Overview cards (all computed from saved answers / the catalogue) ---
    schemes, schemes_note = available_mark_schemes(user)
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        week_ago = datetime.now(timezone.utc) - timedelta(days=7)
        this_week = sum(1 for a in attempts if a.created_at >= week_ago)
        stat_card("task_alt", "Answers marked", str(len(attempts)),
                  f"{this_week} in the last 7 days" if attempts else "None yet")
    if attempts:
        stats = summary_stats(attempts)
        trend = stats["trend"]
        with c2:
            stat_card("monitoring", "Average score", f"{stats['average']:.0%}",
                      "Across all your answers")
        with c3:
            stat_card("trending_up" if (trend or 0) >= 0 else "trending_down", "Last 5 answers",
                      f"{stats['recent']:.0%}",
                      "Mark 6+ answers to see your trend" if trend is None
                      else f"{trend * 100:+.0f} pts vs the 5 before",
                      "" if trend is None else "up" if trend >= 0 else "down")
        with c4:
            stat_card("emoji_events", "Best score", f"{stats['best']:.0%}", "Your highest mark so far")
    else:
        with c2:
            stat_card("monitoring", "Average score", "—", "Appears after your first answer")
        with c3:
            stat_card("trending_up", "Last 5 answers", "—", "Appears after your first answer")
        with c4:
            stat_card("menu_book", "Mark schemes ready", str(schemes), schemes_note)

    # --- 3. Getting started (until complete) + quick actions ------------------
    steps = getting_started(user, attempts)
    incomplete = [s for s in steps if not s[0]]
    if incomplete:
        left, right = st.columns([2, 3], gap="medium")
        with left, st.container(border=True):
            card_head("flag", "Getting started", "Your first steps with Business Marker.")
            checklist([(d, t, desc) for d, t, desc, _ in steps])
            _, title, _, target = incomplete[0]
            if st.button(f"Next: {title.lower()}", icon=":material/arrow_forward:", width="stretch",
                         key="dash_next_step"):
                go(target)
        area = right
    else:
        area = st.container()
    with area:
        section("Quick actions", small=True)
        per_row = 2 if incomplete else 4
        for row in range(0, len(QUICK_ACTIONS), per_row):
            for column, (ico, title, text, target, label) in zip(st.columns(per_row),
                                                                  QUICK_ACTIONS[row:row + per_row]):
                with column, st.container(border=True):
                    card_head(ico, title, text)
                    if st.button(label, key=f"qa_{target}", width="stretch", icon=":material/arrow_forward:"):
                        go(target)

    # --- 3b. Business vocabulary: glossary, flashcards, quiz -------------------
    vocabulary_section(user)

    if not attempts:
        with st.container(border=True):
            empty_state("insights", "Your progress will appear here",
                        "After your first marked answer you'll see your scores over time, your AO1–AO4 skills, "
                        "the topics to revise and your recent activity.")
        return

    # --- 4. Progress over time (hover for details; the buttons pick the range;
    #        no zoom/drag, so the mouse wheel scrolls the page as usual) -------
    section("Your progress")
    chronological = list(reversed(attempts))
    left, right = st.columns([3, 2], gap="medium")
    with left:
        with st.container(border=True):
            head, switch = st.columns([3, 2], vertical_alignment="center")
            with head:
                card_head("show_chart", "Scores over time")
            ranges = {"All": None, "Last 10": 10, "Last 5": 5}
            shown_range = switch.segmented_control("Range", list(ranges), default="All", key="dash_range",
                                                   label_visibility="collapsed") or "All"
            chart = pd.DataFrame({
                "Answer": range(1, len(chronological) + 1),
                "Score (%)": [round(a.percent * 100) for a in chronological],
                "Marks": [f"{a.marks_awarded}/{a.marks_available}" for a in chronological],
                "Date": [f"{a.created_at:%d %b %Y}" for a in chronological],
                "Question": [a.question[:70] + ("…" if len(a.question) > 70 else "") for a in chronological],
            })
            if ranges[shown_range]:
                chart = chart.tail(ranges[shown_range])
            st.altair_chart(progress_chart(chart), use_container_width=True)
            st.caption("Each point is one marked answer, oldest on the left. Hover a point for details. "
                       "Dashed lines: **Strong** (70%) and **Getting there** (40%).")

    # --- 5. Skills (AO1–AO4) ---------------------------------------------------
    with right:
        with st.container(border=True):
            card_head("psychology", "Your skills (AO1–AO4)", "Marks earned ÷ marks available, all answers.")
            totals = skill_totals(attempts)
            assessed = {code: t for code, t in totals.items() if t[1]}
            for code, (earned, available) in totals.items():
                name, _ = ASSESSMENT_OBJECTIVES[code]
                if available:
                    st.progress(earned / available, text=f"**{code} {name}**: {earned}/{available} marks "
                                                         f"({earned / available:.0%})")
                else:
                    st.markdown(f"**{code} {name}**: not assessed yet")
            if assessed:
                weakest = min(assessed, key=lambda c: assessed[c][0] / assessed[c][1])
                st.info(f"**Focus on {weakest} {ASSESSMENT_OBJECTIVES[weakest][0]}**: "
                        f"{ASSESSMENT_OBJECTIVES[weakest][1]}", icon=":material/target:")

    left, right = st.columns([2, 3], gap="medium")

    # --- 6. Topics to revise (click one for quick actions) -----------------------
    with left:
        with st.container(border=True):
            card_head("menu_book", "Topics to revise", "From the feedback on your latest answers.")
            topics = topic_counts(attempts)
            if topics:
                counts = dict(topics)
                picked = st.pills("Topics", [t for t, _ in topics], key="dash_topic", label_visibility="collapsed",
                                  format_func=lambda t: f"{t} · {counts[t]}×")
                st.caption("The number is how many answers flagged it. Click a topic for options.")
                if picked:
                    a, b = st.columns(2)
                    if a.button("Practise it", icon=":material/rate_review:", type="primary", width="stretch",
                                key="dash_practise"):
                        go("mark")
                    if b.button("See those answers", icon=":material/filter_list:", width="stretch",
                                key="dash_find"):
                        st.session_state.history_topic = picked
                        st.session_state.pop("history_topic_chip", None)
                        go("history")
            else:
                empty_state("verified", "Nothing to revise", "No topics have been flagged yet: great work!")

    # --- 7. Recent activity ------------------------------------------------------
    with right:
        with st.container(border=True):
            card_head("history", "Recent activity", "Your latest marked answers.")
            for attempt in attempts[:5]:
                a, b, c = st.columns([5, 2.4, 1.2], vertical_alignment="center")
                a.markdown(f"**{attempt.question[:80]}{'…' if len(attempt.question) > 80 else ''}**  \n"
                           f"<small>{attempt.created_at:%d %b %Y} · {board_label(attempt.board)} · "
                           f"Grade {attempt.grade}</small>", unsafe_allow_html=True)
                b.markdown(f"**{attempt.marks_awarded}/{attempt.marks_available}** &nbsp; {score_verdict(attempt.percent)}"
                           + mini_bar(attempt.percent), unsafe_allow_html=True)
                if c.button("Open", key=f"open_{attempt.id}", help="See the full feedback", width="stretch"):
                    st.session_state.history_selected = attempt.id
                    go("history")
            if len(attempts) > 5 and st.button("See all answers", icon=":material/list:", type="tertiary"):
                go("history")


def _open_vocab(mode: str) -> None:
    """Button callback: open the vocabulary page on one of its three sections."""
    st.session_state.vocab_mode = mode


def vocabulary_section(user: database.User) -> None:
    """BUSINESS VOCABULARY: three cards, one per section of views/vocabulary.py.
    The numbers come from the glossary (mark schemes) and the student's
    flashcard boxes and quiz scores in the database."""
    board, grade = vocabulary.default_scope(user)
    if board is None:
        return
    terms = terms_for(get_glossary(), board, grade)
    if not terms:
        return
    progress = database.vocab_progress(user.id, board)
    found = vocabulary.counts(terms, progress)
    quizzes = database.list_quizzes(user.id, board)
    section("Business vocabulary", f"{len(terms)} key terms from the {board_label(board)} mark schemes "
            f"(Grade {grade} and earlier).")
    cards = [
        ("menu_book", vocabulary.MODES[0], f"All {len(terms)} terms A to Z, with a search bar.", "Open glossary"),
        ("style", vocabulary.MODES[1],
         f"{found['Mastered']} mastered · {found['Learning']} learning · {found['New']} new.", "Practise flashcards"),
        ("quiz", vocabulary.MODES[2],
         (f"Last score {quizzes[0]['score']}/{quizzes[0]['total']}." if quizzes else "Multiple choice, 5–20 questions."),
         "Start a quiz"),
    ]
    for column, (ico, title, text, label) in zip(st.columns(3), cards):
        with column, st.container(border=True):
            card_head(ico, title, text, gold=title == vocabulary.MODES[2])
            if st.button(label, key=f"vocab_{title}", width="stretch", icon=":material/arrow_forward:",
                         on_click=_open_vocab, args=(title,)):
                go("vocabulary")
    if terms:
        st.progress(found["Mastered"] / len(terms),
                    text=f"Vocabulary mastered: **{found['Mastered']}** of {len(terms)} terms")


def progress_chart(data: pd.DataFrame) -> alt.Chart:
    """Line + points with a hover tooltip and dashed verdict thresholds.
    There is deliberately no zoom or drag: the mouse wheel scrolls the page
    as usual, and the All / Last 10 / Last 5 buttons choose the range."""
    first, last = int(data["Answer"].min()), int(data["Answer"].max())
    base = alt.Chart(data).encode(
        # The axis is fixed to exactly the answers shown, so it can never run
        # past the first answer into negative numbers.
        x=alt.X("Answer:Q", axis=alt.Axis(values=list(data["Answer"]), format="d", grid=False),
                scale=alt.Scale(domain=[first, max(last, first + 1)], nice=False,
                                zero=False, padding=12)),
        y=alt.Y("Score (%):Q", title="Score (%)", scale=alt.Scale(domain=[0, 100])),
    )
    hover = alt.selection_point(fields=["Answer"], nearest=True, on="pointerover", empty=False)
    area = base.mark_area(color=GREEN, opacity=0.08)
    line = base.mark_line(color=GREEN, strokeWidth=2.5)
    points = base.mark_circle(color=GREEN, stroke="white", strokeWidth=1.5).encode(
        size=alt.condition(hover, alt.value(180), alt.value(60)),
        color=alt.condition(hover, alt.value(GOLD), alt.value(GREEN)),
        tooltip=["Date", "Question", "Marks", alt.Tooltip("Score (%):Q", title="Score (%)")],
    ).add_params(hover)
    levels = pd.DataFrame({"y": [70, 40], "label": ["Strong", "Getting there"]})
    rules = alt.Chart(levels).mark_rule(color=GOLD, strokeDash=[5, 4], strokeWidth=1.5).encode(y=alt.Y("y:Q", title="Score (%)"))
    labels = alt.Chart(levels).mark_text(align="left", dx=4, dy=-6, color=GOLD_TEXT, fontSize=11,
                                         fontWeight="bold").encode(y=alt.Y("y:Q", title="Score (%)"), x=alt.value(0), text="label:N")
    return (area + rules + labels + line + points).properties(height=270)
