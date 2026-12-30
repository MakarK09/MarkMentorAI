"""
views/mark.py — the "Mark an answer" screen: the RAG + OKF pipeline in action.
==============================================================================

THEORY (for beginners)
----------------------
Streamlit RE-RUNS the script on every click, so a multi-step form needs to
remember which step it is on. We keep that in st.session_state["step"]:

    "answer"  ─► step_answer()   paste question + answer (or upload a photo of
                                 the question: transcription.py types it into the
                                 question box, where the student edits it)
    "details" ─► step_details()  exam board + grade (asked AFTER the answer),
                                 pre-selected from the student's profile,
                                 plus an optional exact paper/question
    "find"    ─► step_find()     ONLY when the question was left out: REVERSE
                                 SEARCH (question_finder.py) lists the questions
                                 the answer fits, with grade, session, marks
                                 and a match % tag; the student picks one and
                                 it becomes the exact question for marking
    run_marking():  ① retriever.retrieve()   OKF filter + BM25 search
                    ② marker.mark_answer()   the AI (Qwen or Claude) marks from those sources
                    ③ database.save_attempt() so the dashboard can track progress
    "results" ─► step_results()  views/results.render_report()
"""

import streamlit as st

import database
from knowledge_framework import Catalogue
from chunker import list_questions
import threading

from marker import MarkingError, mark_answer, warm_up
from retriever import Retriever
from transcription import IMAGE_TYPES, TranscriptionError, transcribe_question
from views.results import render_report, sources_from_retrieval
from grade_keywords import grade_label
from question_finder import FindResult, QuestionFinder, QuestionMatch, question_missing
from views.shared import (active_boards, board_label, coming_soon_note, current_user, get_catalogue,
                          get_finder, get_retriever, go, restore_widget)
from views.theme import card_head, chips, page_header, section, stepper

# Values this screen keeps between re-runs. setdefault only sets them the
# FIRST time, so the student's work is never wiped by a click.
_DEFAULTS = {
    "step": "answer",       # which part of the flow is showing
    "question": "",         # the exam question (optional)
    "answer": "",           # the student's answer
    "board": None,          # chosen exam board (folder name)
    "grade": None,          # chosen grade
    "mark_scheme": None,    # stem of an exactly chosen mark scheme (optional)
    "question_id": None,    # exactly chosen question number (optional)
    "attempt_id": None,     # the saved database row for the latest result
    "find_hint": "",        # words the student remembers from the question (find step)
    "show_more": False,     # find step: show results 6–10 as well
}


def needs_finding() -> bool:
    """True when the student left the question out AND didn't choose the exact
    paper + question either: then we must find the question for them."""
    s = st.session_state
    return question_missing(s.question) and not (s.mark_scheme and s.question_id)


def progress_header(step: str) -> None:
    """The step indicator (views/theme.stepper). Each step says "Done",
    "now" or its number in words, not colour alone, so it also works for
    colour-blind students and screen readers. A "Find your question" step
    appears only for students who left the question out."""
    labels = {"answer": "Your answer", "details": "Exam board & grade",
              "find": "Find your question", "results": "Your feedback"}
    steps = ["answer", "details", "find", "results"]
    if not (needs_finding() or step == "find" or st.session_state.get("found_by_search")):
        steps.remove("find")
    stepper(steps.index(step) + 1, [labels[k] for k in steps])


def step_answer() -> None:
    """Screen 1: collect the student's work. → Next goes to step_details()."""
    progress_header("answer")
    restore_widget("question_input", "question")
    form, side = st.columns([2.2, 1], gap="large")
    # The side column is filled FIRST: a photo transcription writes into the
    # question box, which must happen before that box is drawn.
    with side:
        question_photo()
        with st.container(border=True):
            card_head("lightbulb", "Tips for accurate marking", gold=True)
            st.markdown("- Paste the **question exactly**, including the marks, e.g. `[8]`.\n"
                        "- Paste your **whole answer**, as you'd write it in the exam.\n"
                        "- No question? Leave it empty: we'll **find it from your answer**.\n"
                        "- Know the paper? Choose it on the next step for exact marking.")
    with form:
        _answer_form()


def _answer_form() -> None:
    """The question and answer boxes, live counts, Clear and Next."""
    with st.container(border=True):
        card_head("edit_note", "Your question and answer", "Paste or type them below.")
        st.text_area(
            "The exam question (recommended)",
            key="question_input",
            height=90,
            placeholder="e.g. Analyse one implication for a business of high labour turnover. [5]",
            help="Copying the question in helps the app find the right mark scheme.",
        )
        if not st.session_state.question_input.strip():
            st.caption(":material/manage_search: **No question to hand?** That's fine: leave it empty and after "
                       "the next step we'll find the question from your answer.")
        restore_widget("answer_input", "answer")
        st.text_area("Your answer *", key="answer_input", height=300,
                     placeholder="Type or paste your full answer here…",
                     help="Required. Paste the whole answer, as you'd write it in the exam.")
        # Save copies that survive when these boxes are hidden on later steps.
        st.session_state.question = st.session_state.question_input
        st.session_state.answer = st.session_state.answer_input
        words = len(st.session_state.answer.split())
        stats, clear = st.columns([4, 1], vertical_alignment="center")
        stats.caption(f":material/notes: **{words}** words · {len(st.session_state.answer)} characters · "
                      f"{len([p for p in st.session_state.answer.split(chr(10)) if p.strip()])} paragraph(s)")
        clear.button("Clear", icon=":material/backspace:", type="tertiary", width="stretch",
                     on_click=_clear_inputs, disabled=not (words or st.session_state.question.strip()))
        if words == 0:
            st.caption("Add your answer to continue.")
        # on_click switches the step before the next run, so the next screen is
        # drawn in one clean run (see _go_to).
        st.button("Next: choose exam board and grade", type="primary", disabled=words == 0,
                  icon=":material/arrow_forward:", on_click=_save_and_continue, width="stretch")


def question_photo() -> None:
    """Optional: upload a photo of the question. It is transcribed into the
    question box BELOW (drawn after this, so we may still set its value), where
    the student checks and edits it. Nothing is marked until they press Next
    and "Mark my answer", exactly as when the question is typed."""
    with st.container(border=True, key="question_photo"):
        card_head("photo_camera", "Question on paper?", "Upload a photo and it's typed into the question box "
                                                        "for you to check.")
        photo = st.file_uploader("Photo of the exam question", type=IMAGE_TYPES, key="question_photo_file",
                                     label_visibility="collapsed")
        if photo is None:
            return
        if photo.type in ("image/png", "image/jpeg", "image/webp"):  # browsers can't show HEIC
            st.image(photo, width=220)
        double_check = st.toggle("Double-check (slower, more accurate)", key="question_photo_check")
        if st.button("Transcribe photo", icon=":material/document_scanner:", width="stretch", type="primary"):
            with st.spinner("Reading the photo… on a local model this can take a minute."):
                try:
                    text = transcribe_question(photo.getvalue(), photo.name, double_check)
                except TranscriptionError as error:
                    st.error(str(error), icon=":material/error:")
                    return
            if not text:
                st.warning("No text was found in that photo. Try a sharper, closer picture.", icon=":material/warning:")
                return
            st.session_state.question_input = st.session_state.question = text
            st.toast("Question transcribed", icon=":material/document_scanner:")
            st.success("Transcribed into the question box. **Check it and fix any mistakes** before you "
                       "continue.", icon=":material/edit_note:")


def _save_and_continue() -> None:
    """'Next' button callback: keep the typed question and answer (their boxes
    disappear on the next screen, and Streamlit forgets a hidden box's value),
    then move to the exam board & grade step."""
    st.session_state.question = st.session_state.get("question_input", "")
    st.session_state.answer = st.session_state.get("answer_input", "")
    _go_to("details")


def _clear_inputs() -> None:
    """'Clear' button: empty both boxes (a callback, so it runs before they are drawn)."""
    st.session_state.question_input = st.session_state.answer_input = ""
    st.session_state.question = st.session_state.answer = ""


def answer_summary() -> None:
    """A compact recap of what will be marked, with a way back to edit it."""
    s = st.session_state
    with st.container(border=True, key="card_summary"):
        text, edit = st.columns([5, 1], vertical_alignment="center")
        with text:
            question = s.question.strip()
            card_head("assignment", (question[:140] + ("…" if len(question) > 140 else "")) if question
                      else "No question included: we'll find it from your answer",
                      f"Your answer: {len(s.answer.split())} words")
        edit.button("Edit", icon=":material/edit:", width="stretch", key="summary_edit",
                    on_click=_go_to, args=("answer",))


def step_details(catalogue: Catalogue, retriever: Retriever) -> None:
    """Screen 2: board + grade, then optional exact question.
    → "Mark my answer" calls run_marking()."""
    progress_header("details")
    answer_summary()
    section("Which exam board and grade is this answer for?")
    # Start loading the AI model now, in the background, while the student
    # chooses: by the time they press "Mark my answer" it is ready.
    if not st.session_state.get("warmed_up"):
        st.session_state.warmed_up = True
        threading.Thread(target=warm_up, daemon=True).start()

    boards = active_boards()  # only switched-on boards (config.ACTIVE_BOARDS)
    if len(boards) == 1 and st.session_state.board not in boards:
        st.session_state.board = boards[0]  # only one choice, so choose it for the student
    restore_widget("board_input", "board", boards)
    board = st.radio("Exam board", boards, horizontal=True, format_func=board_label, key="board_input",
                     help=coming_soon_note() or None)
    if coming_soon_note():
        st.caption(f":material/info: {coming_soon_note()}")
    grades = catalogue.grades(board) if board else []
    restore_widget("grade_input", "grade", grades)
    grade = st.radio("Grade", grades, horizontal=True, format_func=lambda g: f"Grade {g}",
                     key="grade_input", disabled=not board)
    st.session_state.board, st.session_state.grade = board, grade

    mark_schemes = retriever.mark_schemes(board, grade) if board and grade else []
    if board and grade:
        # Mark schemes that exist as PDFs but have no Markdown text yet can't be
        # read by the retriever, so we name that problem precisely.
        unconverted = [d for d in catalogue.in_scope(board, grade, doc_types=("mark_schemes",)) if not d.is_readable]
        if not mark_schemes and unconverted:
            st.warning(f"{len(unconverted)} mark scheme PDF(s) for {board_label(board)} haven't been converted to text "
                       "yet, so they can't be used. Press **Convert new PDFs** on the **Add content** page.",
                       icon=":material/warning:")
        elif not mark_schemes:
            st.warning(f"There are no mark schemes for {board_label(board)} grade {grade} (or earlier grades) yet, "
                       "so this answer can't be marked. Ask your teacher to add them on the **Add content** page.",
                       icon=":material/warning:")
        else:
            st.caption(f":material/check_circle: Using {len(mark_schemes)} mark scheme(s) from grade {grade} "
                       "and earlier grades.")

        # The optional exact question makes retrieval certain instead of a search.
        with st.expander("Know the exact paper and question? Choose it for the most accurate marking",
                         icon=":material/target:"):
            options = [None] + [d.stem for d in mark_schemes]
            by_stem = {d.stem: d for d in mark_schemes}
            restore_widget("paper_input", "mark_scheme", options)
            stem = st.selectbox("Paper", options, key="paper_input",
                                format_func=lambda s: "Not sure — find it for me" if s is None
                                else f"{by_stem[s].title} (grade {by_stem[s].grade})")
            question_id = None
            if stem:
                questions = list_questions(by_stem[stem])
                ids = [None] + [c.question for c in questions]
                previews = {c.question: c.question_preview for c in questions}
                restore_widget("question_id_input", "question_id", ids)
                question_id = st.selectbox("Question", ids, key="question_id_input",
                                           format_func=lambda q: "Not sure — find it for me" if q is None
                                           else f"{q} — {previews[q][:90]}")
            st.session_state.mark_scheme, st.session_state.question_id = stem, question_id

    finding = needs_finding()
    if finding and mark_schemes:
        st.info("You didn't include the question, so next we'll **find it from your answer**: you'll see the "
                "questions it fits best and pick yours.", icon=":material/manage_search:")
    left, right, _ = st.columns([1, 1.6, 3])
    if left.button("Back", icon=":material/arrow_back:", width="stretch"):
        st.session_state.step = "answer"
        st.rerun()
    if finding:
        # on_click runs BEFORE the next run draws anything, so the new step
        # appears in one clean run (no half-drawn screen, no stray clicks).
        right.button("Find my question", type="primary", disabled=not mark_schemes,
                     icon=":material/manage_search:", width="stretch", on_click=_go_to, args=("find",))
    elif right.button("Mark my answer", type="primary", disabled=not mark_schemes, icon=":material/task_alt:",
                      width="stretch"):
        run_marking(retriever)


# ---------------------------------------------------------------------------
# STEP "find": reverse search (question_finder.py) for students who left out
# the question. Shows ranked question cards; picking one sets the EXACT paper
# and question, then marks straight away via run_marking().
# ---------------------------------------------------------------------------
FIRST_RESULTS = 5   # cards shown at first; "Show more" reveals the rest


def step_find(catalogue: Catalogue, retriever: Retriever, finder: QuestionFinder) -> None:
    s = st.session_state
    progress_header("find")
    n_schemes = len(retriever.mark_schemes(s.board, s.grade))
    section("Which question did you answer?",
            f"You didn't include the question, so we searched {n_schemes} {board_label(s.board)} mark schemes "
            f"(grade {s.grade} and earlier) for questions your answer fits. Pick yours and it will be marked "
            "against that question's mark scheme.")

    # Optional refine box: a few remembered words count double in the search.
    restore_widget("find_hint_input", "find_hint")
    st.text_input("Remember any words from the question? (optional)", key="find_hint_input",
                  placeholder="e.g. trade union, niche marketing, evaluate",
                  help="Press Enter to search again. A few words from the question lift it to the top.")
    s.find_hint = s.find_hint_input
    with st.expander("Your answer", icon=":material/notes:"):
        st.write(s.answer)

    result = finder.find(s.board, s.grade, s.answer, s.find_hint)
    _grade_hint(result, catalogue, retriever)

    if not result.matches:
        st.warning("No questions to search for this board and grade yet.", icon=":material/warning:")
    else:
        if not result.close_match:
            st.warning("**No close match.** None of the questions fits your answer well, so the list below is "
                       "only the closest. Add words from the question above, or type the question yourself.",
                       icon=":material/search_off:")
        shown = result.matches if s.show_more else result.matches[:FIRST_RESULTS]
        for rank, match in enumerate(shown, start=1):
            _question_card(rank, match, retriever)
        if not s.show_more and len(result.matches) > FIRST_RESULTS:
            st.button(f"Show {len(result.matches) - FIRST_RESULTS} more matches", icon=":material/expand_more:",
                      type="tertiary", on_click=lambda: st.session_state.update(show_more=True))

    st.divider()
    left, right, _ = st.columns([1, 2.4, 2.2])
    left.button("Back", icon=":material/arrow_back:", width="stretch", key="find_back",
                on_click=_go_to, args=("details",))
    right.button("None of these: I'll type the question", icon=":material/edit:", width="stretch",
                 on_click=_go_to, args=("answer",))


def _go_to(step: str) -> None:
    """Button callback: switch step (and start the find list collapsed)."""
    st.session_state.step = step
    st.session_state.show_more = False


def _grade_hint(result: FindResult, catalogue: Catalogue, retriever: Retriever) -> None:
    """Show which grade the ANSWER's vocabulary belongs to (grade_keywords.py).
    If it is a later grade than the one chosen, offer to search that grade."""
    s = st.session_state
    guess = result.answer_grade
    if not guess or guess.grade is None:
        return
    terms = ", ".join(dict.fromkeys(guess.evidence))[:120]
    st.html('<div style="margin:.2rem 0 .6rem 0"><span style="font-size:.86rem;color:#4A6357">'
            'Your answer reads like:&nbsp;</span>'
            + chips([f"{grade_label(s.board, guess.grade)} ({guess.confidence:.0%})"]) + "</div>")
    st.caption(f"Key terms spotted: {terms}")
    later = [g for g in catalogue.grades(s.board) if g > s.grade]
    if guess.grade in later:
        has_schemes = any(d.grade == guess.grade for d in retriever.mark_schemes(s.board, guess.grade))
        message = (f"Your answer uses **{grade_label(s.board, guess.grade)}** vocabulary, but you chose "
                   f"Grade {s.grade}, so Grade {guess.grade} questions weren't searched.")
        if not has_schemes:
            st.warning(message + f" There are no Grade {guess.grade} mark schemes in the app yet, so it can't be "
                       "marked until they're added.", icon=":material/school:")
        else:
            st.warning(message, icon=":material/school:")
            st.button(f"Search Grade {guess.grade} instead", icon=":material/swap_vert:",
                      on_click=_switch_grade, args=(guess.grade,))


def _switch_grade(grade: int) -> None:
    st.session_state.grade = grade
    st.session_state.pop("grade_input", None)  # the grade radio refills from the saved value


def _question_card(rank: int, match: QuestionMatch, retriever: Retriever) -> None:
    """One result: rank + match tag, the question, its tags, and a pick button."""
    chunk = match.chunk
    badge = {"High": "strong", "Medium": "mid", "Low": "low"}[match.level]
    tags = [match.grade_tag, f"{chunk.document.session} {chunk.document.year}",
            QuestionMatch.session_tag(chunk).split(" · ")[1], f"Question {chunk.question}"]
    if chunk.marks:
        tags.append(f"{chunk.marks} mark{'s' if chunk.marks != 1 else ''}")
    if match.topic:
        tags.append(match.topic)
    with st.container(border=True, key=f"match_card_{rank}"):
        text, action = st.columns([5, 1.35], vertical_alignment="center")
        with text:
            st.html(f'<div style="margin-bottom:.35rem"><strong>#{rank}</strong>&nbsp;&nbsp;'
                    f'<span class="badge {badge}">{int(round(match.match * 100))}% match · {match.level}</span></div>')
            st.markdown(f"**{match.text}**")
            st.html(f"<div>{chips(tags)}</div>")
            if match.also_in:
                others = [QuestionMatch.session_tag(c) for c in match.also_in]
                more = f" and {len(others) - 3} more" if len(others) > 3 else ""
                st.caption(f":material/history: Also asked in: {'; '.join(others[:3])}{more}")
        if action.button("This is my question", key=f"pick_{rank}", type="primary" if rank == 1 else "secondary",
                         icon=":material/check:", width="stretch",
                         help=f"Mark my answer against: {match.text[:120]}"):
            _choose(match, retriever)


def _choose(match: QuestionMatch, retriever: Retriever) -> None:
    """Make the picked question the EXACT question (same as choosing it in the
    paper/question menu on step 2), then mark straight away."""
    s = st.session_state
    s.question = match.text
    s.mark_scheme, s.question_id = match.chunk.document.stem, match.chunk.question
    s.found_by_search = True
    for key in ("question_input", "paper_input", "question_id_input"):
        st.session_state.pop(key, None)   # widgets refill from the saved values
    run_marking(retriever)


def run_marking(retriever: Retriever) -> None:
    """The RAG pipeline: ① retrieve ➜ ② generate ➜ ③ save. The result is shown
    by step_results() on the next re-run."""
    s = st.session_state
    user = current_user()
    board_name = board_label(s.board)
    mark_scheme = next((d for d in retriever.mark_schemes(s.board, s.grade) if d.stem == s.mark_scheme), None)

    # st.status shows a live checklist so the student can see what is happening.
    with st.status("Marking your answer…", expanded=True) as status:
        st.write(f":material/search: Searching {board_name} mark schemes for grade {s.grade} and earlier…")
        retrieval = retriever.retrieve(s.board, s.grade, s.question, s.answer, mark_scheme, s.question_id)
        if not retrieval.found_anything:
            status.update(label="No matching mark scheme found", state="error")
            st.error("I couldn't find a mark scheme that matches this question. Paste the exact question text, "
                     "or choose the paper and question from the exact-question menu above.")
            return
        # Only a count here: the ONE question actually used is named on the
        # results screen, after the AI has picked it from these candidates.
        for note in retrieval.missing_context:
            st.warning(note + " The answer is marked without it.", icon=":material/info:")
        n = len(retrieval.question_chunks)
        st.write(f":material/description: Found {n} possible matching question{'s' if n != 1 else ''} in the mark schemes.")
        st.write(":material/rule: Comparing your answer with the mark scheme (on a local model this can take a few minutes)…")
        try:
            report = mark_answer(retrieval, board_name, s.grade, s.question, s.answer)
        except MarkingError as error:
            status.update(label="Marking failed", state="error")
            st.error(str(error))
            return
        status.update(label="Marked!", state="complete")

    # Only answers that matched a mark scheme are saved, so the dashboard's
    # averages are never dragged down by "couldn't mark" results.
    s.report, s.sources = report, sources_from_retrieval(retrieval, report)
    s.attempt_id = (database.save_attempt(user.id, s.board, s.grade, s.question, s.answer, report, s.sources)
                    if report.matched_question else None)
    s.step = "results"
    s.just_marked = True  # step_results() shows a one-off toast
    st.rerun()


def step_results() -> None:
    progress_header("results")
    report = st.session_state.report
    if st.session_state.pop("just_marked", False) and report.matched_question:
        st.toast(f"Marked: {report.marks_awarded}/{report.marks_available}", icon=":material/task_alt:")
        if report.marks_available and report.marks_awarded == report.marks_available:
            st.balloons()  # full marks!
    render_report(st.session_state.report, st.session_state.sources)
    if st.session_state.attempt_id:
        st.caption(":material/cloud_done: Saved to your history and dashboard.")

    st.divider()
    a, b, c = st.columns(3)
    if a.button("Mark another answer", type="primary", icon=":material/rate_review:", width="stretch"):
        reset_flow()
        st.rerun()
    if b.button("Edit this answer and re-mark", icon=":material/edit:", width="stretch"):
        st.session_state.step = "answer"
        st.rerun()
    if c.button("Go to my dashboard", icon=":material/space_dashboard:", width="stretch"):
        go("dashboard")


def reset_flow() -> None:
    """Clear the answer but keep board and grade (probably the same course)."""
    for key in ("question", "answer", "mark_scheme", "question_id", "attempt_id", "report", "sources"):
        st.session_state[key] = "" if key in ("question", "answer") else None
    st.session_state.find_hint, st.session_state.show_more = "", False
    st.session_state.pop("found_by_search", None)
    for widget_key in ("question_input", "answer_input", "paper_input", "question_id_input", "question_photo_file",
                       "find_hint_input"):
        st.session_state.pop(widget_key, None)
    st.session_state.step = "answer"


def page() -> None:
    """Entry point called by app.py's navigation."""
    user = current_user()
    for key, default in _DEFAULTS.items():
        st.session_state.setdefault(key, default)
    # Pre-select the student's usual board and grade (from their profile) the
    # first time; they can still change it on step 2.
    if st.session_state.board is None and user and user.board:
        st.session_state.board, st.session_state.grade = user.board, user.grade

    page_header("Mark an answer", "Get your mark and examiner-style feedback, taken only from the official mark "
                "schemes and examiner reports.", eyebrow="Assessment")
    step = st.session_state.step
    if step == "answer":
        step_answer()
    elif step == "details":
        step_details(get_catalogue(), get_retriever())
    elif step == "find":
        step_find(get_catalogue(), get_retriever(), get_finder())
    elif step == "results" and st.session_state.get("report"):
        step_results()
    else:
        st.session_state.step = "answer"
        st.rerun()
