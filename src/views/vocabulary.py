"""
views/vocabulary.py — BUSINESS VOCABULARY: glossary, flashcards and a quiz.
==========================================================================

THEORY (for beginners)
----------------------
"Define the term…" questions are the easiest marks in a Business exam, but
only if the definition is precise. This page helps students learn the exact
definitions EXAMINERS reward, in three steps that build on each other:

  1. DEFINITION GLOSSARY: look a term up. Every term, A→Z, with a search
     bar, A–Z letter buttons and a topic filter.
  2. LEARNING DEFINITIONS: flashcards. See the term, try to recall the
     definition, flip the card, then say honestly whether you knew it.
     This is "active recall", one of the best-tested ways to memorise.
  3. FLASHCARD QUIZ: multiple choice. Pick the right term for a definition
     (or the right definition for a term). Wrong options are taken from the
     SAME topic where possible, so they are close enough to make you think.

All three share one memory per student (the Leitner boxes in
database.py): "I knew it" and right answers move a term up a box, misses
send it back to box 1, and the flashcards show low-box terms first. So time
goes where it is needed most, and the dashboard can show "12 mastered".

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    glossary.build_glossary()  ─► views/shared.get_glossary()  (cached, A→Z)
            │                          │
            │   glossary.terms_for(board, grade)   OKF: this grade + earlier
            ▼                          ▼
    page() ─► choose_scope() ─► overview() ─► one of:
                                   glossary_view()   search + letters + topics
                                   learn_view()      flashcards ─► database.record_vocab()
                                   quiz_view()       questions  ─► database.record_vocab()
                                                               ─► database.save_quiz()
    views/dashboard.py  shows the same counts and opens a section here by
                        setting st.session_state["vocab_mode"] before go("vocabulary").
"""

import random
import re
from html import escape
from typing import Dict, List, Optional

import streamlit as st

import database
from glossary import Term, terms_for
from views.shared import active_boards, board_label, current_user, get_catalogue, get_glossary
from views.theme import card_head, chips, empty_state, page_header, section, stat_card, status_pill, verdict_badge

# The three sections, in learning order (also used by the dashboard).
MODES = ["Definition glossary", "Learning definitions", "Flashcard quiz"]
MODE_ICONS = {"Definition glossary": ":material/menu_book:", "Learning definitions": ":material/style:",
              "Flashcard quiz": ":material/quiz:"}


# ---------------------------------------------------------------------------
# 1. SMALL HELPERS
# ---------------------------------------------------------------------------
def status_of(term: Term, progress: Dict[str, dict]) -> str:
    """'Mastered' (box 4), 'Learning' (boxes 1–3) or 'New' (never practised)."""
    box = progress.get(term.key, {}).get("box", 0)
    return "Mastered" if box >= database.MASTERED_BOX else "Learning" if box >= 1 else "New"


STATUS_TONE = {"Mastered": "success", "Learning": "warning", "New": "neutral"}


def counts(terms: List[Term], progress: Dict[str, dict]) -> Dict[str, int]:
    found = {"Mastered": 0, "Learning": 0, "New": 0}
    for t in terms:
        found[status_of(t, progress)] += 1
    return found


def default_scope(user) -> tuple:
    """The student's board and grade from their profile (or sensible defaults)."""
    boards = active_boards()
    board = user.board if user and user.board in boards else (boards[0] if boards else None)
    grades = get_catalogue().grades(board) if board else []
    grade = user.grade if user and user.grade in grades else (grades[-1] if grades else None)
    return board, grade


def mask(definition: str, term: Term) -> str:
    """Hide the term inside its own definition ("Opportunity cost is …" →
    "_____ is …"), so a 'which term is this?' question doesn't give it away."""
    words = [re.escape(w) for w in re.findall(r"[A-Za-z]+", re.sub(r"\([^)]*\)", "", term.term))]
    if not words:
        return definition
    pattern = r"\b" + r"[\s\-/]*".join(words) + r"(?:s|es)?\b"
    hidden = re.sub(pattern, "_____", definition, flags=re.IGNORECASE)
    for short in re.findall(r"\(([A-Z]{2,})\)", term.term):          # "(JIT)", "(CSR)"
        hidden = re.sub(rf"\b{short}\b", "_____", hidden)
    return hidden


def highlight(text: str, query: str) -> str:
    """HTML-escape the text, then wrap every search word in <mark>."""
    safe = escape(text)
    for word in sorted(set(query.lower().split()), key=len, reverse=True):
        if len(word) >= 2:
            safe = re.sub(f"({re.escape(escape(word))})", r'<mark class="hit">\1</mark>', safe, flags=re.IGNORECASE)
    return safe


# ---------------------------------------------------------------------------
# 2. THE PAGE
# ---------------------------------------------------------------------------
def choose_scope(user) -> tuple:
    """Exam board + grade (OKF: a grade includes every earlier grade)."""
    boards = active_boards()
    board, grade = default_scope(user)
    if not boards or board is None:
        return None, None
    c1, c2, c3 = st.columns([2, 1.4, 3], vertical_alignment="bottom")
    board = c1.selectbox("Exam board", boards, index=boards.index(board), format_func=board_label, key="vocab_board")
    grades = get_catalogue().grades(board)
    grade = c2.selectbox("Grade", grades, format_func=lambda g: f"Grade {g}", key="vocab_grade",
                         index=grades.index(grade) if grade in grades else len(grades) - 1)
    c3.caption("Terms come from the official mark schemes for this grade **and earlier grades**, "
               "so the definitions are the ones examiners give full marks for.")
    return board, grade


def overview(terms: List[Term], progress: Dict[str, dict], quizzes: List[dict]) -> None:
    found = counts(terms, progress)
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        stat_card("menu_book", "Terms to learn", str(len(terms)), "From the mark schemes")
    with c2:
        stat_card("verified", "Mastered", str(found["Mastered"]),
                  f"{found['Mastered'] / len(terms):.0%} of all terms" if terms else "")
    with c3:
        stat_card("autorenew", "Still learning", str(found["Learning"]), f"{found['New']} not started yet")
    with c4:
        last = quizzes[0] if quizzes else None
        stat_card("quiz", "Last quiz", f"{last['score']}/{last['total']}" if last else "—",
                  f"Best {max(q['score'] / q['total'] for q in quizzes):.0%}" if quizzes else "Take a quiz to see your score")


def page() -> None:
    user = current_user()
    page_header("Business vocabulary", "Learn the key terms and their exact definitions from the official mark "
                "schemes: look them up, practise with flashcards, then test yourself.", eyebrow="Learn")
    with st.container(border=True):
        board, grade = choose_scope(user)
    if board is None:
        empty_state("folder_off", "No exam boards yet", "No exam boards are switched on yet.")
        return
    terms = terms_for(get_glossary(), board, grade)
    if not terms:
        empty_state("menu_book", "No terms yet",
                    "None of the mark schemes for this grade has a 'Define the term…' or 'Explain the term…' "
                    "question yet. Add mark schemes on the Add content page, then refresh the library.")
        return
    progress = database.vocab_progress(user.id, board)
    quizzes = database.list_quizzes(user.id, board)
    overview(terms, progress, quizzes)

    # Which section? A segmented control (not tabs) so the dashboard can open
    # a chosen section, and so only the chosen one is drawn (faster).
    st.session_state.setdefault("vocab_mode", MODES[0])
    if st.session_state.get("vocab_mode") not in MODES:
        st.session_state.vocab_mode = st.session_state.get("vocab_mode_last", MODES[0])
    mode = st.segmented_control("Section", MODES, key="vocab_mode", width="stretch",
                                format_func=lambda m: m, label_visibility="collapsed") \
        or st.session_state.get("vocab_mode_last", MODES[0])
    st.session_state.vocab_mode_last = mode

    if mode == MODES[0]:
        glossary_view(terms, progress)
    elif mode == MODES[1]:
        learn_view(terms, progress, user, board)
    else:
        quiz_view(terms, progress, user, board, grade, quizzes)


# ---------------------------------------------------------------------------
# 3. DEFINITION GLOSSARY — A→Z, search, letters, topics
# ---------------------------------------------------------------------------
def glossary_view(terms: List[Term], progress: Dict[str, dict]) -> None:
    section("Definition glossary", "Every key term in alphabetical order. Search, jump to a letter or pick a topic.")
    c1, c2, c3 = st.columns([3, 1.6, 1.4], vertical_alignment="bottom")
    query = c1.text_input("Search terms and definitions", key="gl_search", icon=":material/search:",
                          placeholder="e.g. cash flow, inventory, motivation…",
                          help="Finds the words in the term or its definition. Press Enter to search.").strip()
    topics = sorted({t.topic for t in terms if t.topic})
    topic = c2.selectbox("Topic", ["All topics"] + topics + (["Other"] if any(not t.topic for t in terms) else []),
                         key="gl_topic")
    status = c3.selectbox("Show", ["All terms", "New", "Learning", "Mastered"], key="gl_status")

    letters = sorted({t.letter for t in terms})
    letter = st.pills("Jump to letter", ["All"] + letters, key="gl_letter", default="All",
                      help="Show only the terms that start with this letter.") or "All"

    words = query.lower().split()
    shown = [t for t in terms
             if all(w in f"{t.term} {t.definition}".lower() for w in words)
             and (topic == "All topics" or (t.topic or "Other") == topic)
             and (status == "All terms" or status_of(t, progress) == status)
             and (letter == "All" or t.letter == letter)]
    st.caption(f"Showing **{len(shown)}** of {len(terms)} terms, A to Z.")
    if not shown:
        empty_state("search_off", "No terms match", "Try fewer or different words, or clear the filters.")
        return

    current = None
    for term in shown:
        if term.letter != current:
            current = term.letter
            st.html(f'<div class="letter-head" role="heading" aria-level="3">{escape(current)}</div>')
        with st.container(border=True):
            state = status_of(term, progress)
            st.html(f'<div class="term-title">{highlight(term.term, query)} &nbsp;'
                    f'{status_pill(state, STATUS_TONE[state])}</div>'
                    f'<div class="term-def">{highlight(term.definition, query)}</div>'
                    + (f'<div class="term-meta">{chips([term.topic])}</div>' if term.topic else ""))
            with st.expander("Exam tips and where it was asked", icon=":material/lightbulb:"):
                if term.partial:
                    st.markdown(f"**Only earns partial credit:** {term.partial}  \n"
                                "_Add the detail in the full definition above to get both marks._")
                st.markdown("**Asked in:** " + "; ".join(term.sources))


# ---------------------------------------------------------------------------
# 4. LEARNING DEFINITIONS — flashcards with the Leitner boxes
# ---------------------------------------------------------------------------
DECKS = ["Terms I haven't mastered", "New terms only", "All terms"]
DIRECTIONS = ["Term → definition", "Definition → term"]


def _build_deck(terms: List[Term], progress: Dict[str, dict], deck: str, topic: str) -> List[str]:
    """The cards to practise, LOWEST box first (shuffled within a box)."""
    pool = [t for t in terms if topic == "All topics" or (t.topic or "Other") == topic]
    if deck == DECKS[0]:
        pool = [t for t in pool if status_of(t, progress) != "Mastered"]
    elif deck == DECKS[1]:
        pool = [t for t in pool if status_of(t, progress) == "New"]
    rng = random.Random()
    rng.shuffle(pool)
    pool.sort(key=lambda t: progress.get(t.key, {}).get("box", 0))   # stable sort keeps the shuffle inside a box
    return [t.key for t in pool]


def _answer_card(user_id: int, board: str, key: str, knew_it: bool) -> None:
    """Button callback: save the answer, then move to the next card (face down)."""
    database.record_vocab(user_id, board, key, knew_it)
    s = st.session_state
    (s.fc_known if knew_it else s.fc_unsure).append(key)
    s.fc_index += 1
    s.fc_flipped = False


def learn_view(terms: List[Term], progress: Dict[str, dict], user, board: str) -> None:
    section("Learning definitions", "Read the card, say the answer out loud or in your head, then flip it. "
            "Be honest: cards you don't know come back sooner.")
    s = st.session_state
    c1, c2, c3 = st.columns([1.6, 1.6, 1.6], vertical_alignment="bottom")
    deck = c1.selectbox("Cards", DECKS, key="fc_deck_choice")
    topics = sorted({t.topic for t in terms if t.topic})
    topic = c2.selectbox("Topic", ["All topics"] + topics + (["Other"] if any(not t.topic for t in terms) else []),
                         key="fc_topic")
    direction = c3.selectbox("Show first", DIRECTIONS, key="fc_direction")

    # Rebuild the deck whenever the settings change (or the student asks).
    signature = (board, deck, topic, len(terms))
    if s.get("fc_signature") != signature:
        s.fc_signature = signature
        s.fc_deck = _build_deck(terms, progress, deck, topic)
        s.fc_index, s.fc_flipped, s.fc_known, s.fc_unsure = 0, False, [], []
    by_key = {t.key: t for t in terms}
    cards = [k for k in s.fc_deck if k in by_key]

    if not cards:
        empty_state("celebration", "Nothing to practise here",
                    "You've mastered every term in this selection. Choose 'All terms' to revise them anyway, "
                    "or test yourself in the Flashcard quiz.")
        return

    # --- the end of the deck: a short summary ---------------------------------
    if s.fc_index >= len(cards):
        with st.container(border=True):
            card_head("task_alt", "Deck finished!", f"You went through {len(cards)} cards.")
            a, b = st.columns(2)
            a.metric("I knew it", len(s.fc_known))
            b.metric("Still learning", len(s.fc_unsure))
            if s.fc_unsure:
                st.markdown("**Come back to:** " + ", ".join(by_key[k].term for k in s.fc_unsure if k in by_key))
            x, y = st.columns(2)
            if x.button("Practise again", icon=":material/replay:", type="primary", width="stretch", key="fc_again"):
                s.fc_signature = None
                st.rerun()
            if y.button("Test me in a quiz", icon=":material/quiz:", width="stretch", key="fc_to_quiz"):
                s.vocab_mode = MODES[2]
                st.rerun()
        return

    term = by_key[cards[s.fc_index]]
    state = status_of(term, progress)
    st.progress(s.fc_index / len(cards),
                text=f"Card **{s.fc_index + 1}** of {len(cards)} · {len(s.fc_known)} known · "
                     f"{len(s.fc_unsure)} still learning")

    term_first = direction == DIRECTIONS[0]
    front = (f'<div class="side">Term</div><div class="big">{escape(term.term)}</div>' if term_first else
             f'<div class="side">Definition</div><div class="def">{escape(mask(term.definition, term))}</div>')
    back = (f'<div class="side">Definition</div><div class="def">{escape(term.definition)}</div>' if term_first else
            f'<div class="side">Term</div><div class="big">{escape(term.term)}</div>'
            f'<div class="def" style="margin-top:.6rem">{escape(term.definition)}</div>')
    if not s.fc_flipped:
        st.html(f'<div class="flashcard" role="region" aria-label="Flashcard, front">{front}'
                f'<div class="hint">{escape(state)} · think of the answer, then flip the card</div></div>')
        a, b = st.columns([1, 3])
        if a.button("Back", icon=":material/arrow_back:", width="stretch", key="fc_back",
                    disabled=s.fc_index == 0, help="See the previous card again"):
            s.fc_index -= 1
            st.rerun()
        if b.button("Flip the card", icon=":material/flip:", type="primary", width="stretch", key="fc_flip"):
            s.fc_flipped = True
            st.rerun()
    else:
        st.html(f'<div class="flashcard back" role="region" aria-label="Flashcard, back">{back}'
                + (f'<div class="hint">Only partial credit: {escape(term.partial)}</div>' if term.partial else "")
                + "</div>")
        a, b = st.columns(2)
        a.button("Still learning", icon=":material/close:", width="stretch", key="fc_unsure_btn",
                 on_click=_answer_card, args=(user.id, board, term.key, False),
                 help="This card comes back soon.")
        b.button("I knew it", icon=":material/check:", type="primary", width="stretch", key="fc_knew_btn",
                 on_click=_answer_card, args=(user.id, board, term.key, True),
                 help="This card moves up a box and comes back less often.")
    if st.button("Shuffle and start again", icon=":material/shuffle:", type="tertiary", key="fc_restart"):
        s.fc_signature = None
        st.rerun()


# ---------------------------------------------------------------------------
# 5. FLASHCARD QUIZ — multiple choice
# ---------------------------------------------------------------------------
KINDS = ["Mixed", "Pick the term", "Pick the definition"]


def make_quiz(terms: List[Term], progress: Dict[str, dict], size: int, kind: str,
              focus_weak: bool, only: Optional[List[str]] = None, seed: Optional[int] = None) -> List[dict]:
    """Build the questions. Each has ONE right answer and up to 3 wrong ones,
    taken from the same topic where possible (so they are plausible)."""
    rng = random.Random(seed)
    pool = [t for t in terms if only is None or t.key in only]
    rng.shuffle(pool)
    if focus_weak:   # terms the student knows least come first
        pool.sort(key=lambda t: progress.get(t.key, {}).get("box", 0))
    questions = []
    for i, target in enumerate(pool[:size]):
        ask_term = kind == KINDS[1] or (kind == KINDS[0] and i % 2 == 0)
        same_topic = [t for t in terms if t.key != target.key and t.topic and t.topic == target.topic]
        others = [t for t in terms if t.key != target.key and t not in same_topic]
        rng.shuffle(same_topic)
        rng.shuffle(others)
        wrong: List[Term] = []
        for t in same_topic + others:            # same topic first, then anything
            label = t.term if ask_term else t.definition
            if label.lower() != (target.term if ask_term else target.definition).lower() and \
                    label.lower() not in (w.term.lower() if ask_term else w.definition.lower() for w in wrong):
                wrong.append(t)
            if len(wrong) == 3:
                break
        options = [target] + wrong
        rng.shuffle(options)
        questions.append({
            "key": target.key,
            "ask_term": ask_term,
            "prompt": mask(target.definition, target) if ask_term else target.term,
            "options": [o.term if ask_term else o.definition for o in options],
            "answer": options.index(target),
        })
    return questions


def _start_quiz(questions: List[dict]) -> None:
    st.session_state.qz = {"questions": questions, "i": 0, "checked": False, "right": [], "wrong": [],
                           "saved": False}


def _check(user_id: int, board: str) -> None:
    """Button callback: mark the chosen option and update the Leitner box."""
    qz = st.session_state.qz
    q = qz["questions"][qz["i"]]
    choice = st.session_state.get(f"qz_choice_{qz['i']}")
    if choice is None:
        return
    correct = q["options"].index(choice) == q["answer"]
    (qz["right"] if correct else qz["wrong"]).append(q["key"])
    database.record_vocab(user_id, board, q["key"], correct)
    qz["checked"] = True


def _next() -> None:
    qz = st.session_state.qz
    qz["i"] += 1
    qz["checked"] = False


def quiz_view(terms: List[Term], progress: Dict[str, dict], user, board: str, grade: int,
              quizzes: List[dict]) -> None:
    section("Flashcard quiz", "Multiple choice: pick the right answer, then check it. "
            "Right answers move a term up a box; wrong ones send it back to the flashcards.")
    s = st.session_state
    by_key = {t.key: t for t in terms}
    qz = s.get("qz")
    if qz and any(q["key"] not in by_key for q in qz["questions"]):   # board/grade changed
        qz = s.qz = None

    # --- set-up ------------------------------------------------------------------
    if not qz:
        with st.container(border=True):
            card_head("tune", "Set up your quiz", "Choose how many questions and what kind.")
            c1, c2, c3 = st.columns([1.4, 1.6, 1.6], vertical_alignment="bottom")
            sizes = [n for n in (5, 10, 15, 20) if n <= len(terms)] or [len(terms)]
            size = c1.selectbox("Questions", sizes, index=min(1, len(sizes) - 1), key="qz_size")
            kind = c2.selectbox("Question type", KINDS, key="qz_kind",
                                help="Pick the term: you see a definition and choose its term. "
                                     "Pick the definition: you see a term and choose its definition.")
            topics = sorted({t.topic for t in terms if t.topic})
            topic = c3.selectbox("Topic", ["All topics"] + topics, key="qz_topic")
            focus = st.toggle("Focus on the terms I know least", value=True, key="qz_focus")
            pool = [t for t in terms if topic == "All topics" or t.topic == topic]
            if len(pool) < 2:
                st.info("This topic has too few terms for a quiz. Choose another topic.")
                return
            if st.button("Start quiz", icon=":material/play_arrow:", type="primary", key="qz_start"):
                _start_quiz(make_quiz(terms, progress, min(size, len(pool)), kind, focus,
                                      only=[t.key for t in pool]))
                st.rerun()
        if quizzes:
            section("Your recent quizzes", small=True)
            for q in quizzes[:5]:
                st.markdown(f"**{q['score']}/{q['total']}** &nbsp; {verdict_badge(q['score'] / q['total'])} "
                            f"&nbsp; <small>{q['created_at'][:10]} · Grade {q['grade']}</small>",
                            unsafe_allow_html=True)
        return

    questions = qz["questions"]
    total = len(questions)

    # --- results ------------------------------------------------------------------
    if qz["i"] >= total:
        score = len(qz["right"])
        if not qz["saved"]:
            database.save_quiz(user.id, board, grade, score, total)
            qz["saved"] = True
        with st.container(border=True):
            card_head("emoji_events", f"You scored {score} out of {total}", None, gold=True)
            st.markdown(f"{verdict_badge(score / total)} &nbsp; **{score / total:.0%}**", unsafe_allow_html=True)
            if qz["wrong"]:
                st.markdown("**Terms to go over again:**")
                for key in qz["wrong"]:
                    t = by_key.get(key)
                    if t:
                        st.markdown(f"- **{t.term}**: {t.definition}")
            else:
                st.success("Perfect score: every answer was right!", icon=":material/celebration:")
            a, b = st.columns(2)
            if qz["wrong"] and a.button("Retry the ones I missed", icon=":material/replay:", type="primary",
                                        width="stretch", key="qz_retry"):
                _start_quiz(make_quiz(terms, progress, len(qz["wrong"]), s.get("qz_kind", KINDS[0]), False,
                                      only=list(qz["wrong"])))
                st.rerun()
            if b.button("New quiz", icon=":material/add:", width="stretch", key="qz_new"):
                s.qz = None
                st.rerun()
        return

    # --- one question ----------------------------------------------------------------
    q = questions[qz["i"]]
    st.progress(qz["i"] / total, text=f"Question **{qz['i'] + 1}** of {total} · score {len(qz['right'])}")
    with st.container(border=True):
        if q["ask_term"]:
            st.html(f'<div class="quiz-q"><b>Which term has this definition?</b><br>{escape(q["prompt"])}</div>')
        else:
            st.html(f'<div class="quiz-q"><b>What is the definition of “{escape(q["prompt"])}”?</b></div>')
        choice = st.radio("Choose one answer", q["options"], index=None, key=f"qz_choice_{qz['i']}",
                          disabled=qz["checked"], label_visibility="collapsed")
        if not qz["checked"]:
            st.button("Check answer", icon=":material/check:", type="primary", disabled=choice is None,
                      key=f"qz_check_{qz['i']}", on_click=_check, args=(user.id, board),
                      help=None if choice is not None else "Choose an answer first.")
        else:
            t = by_key[q["key"]]
            right = q["options"].index(choice) == q["answer"] if choice is not None else False
            if right:
                st.success(f"**Correct!** {t.term}: {t.definition}", icon=":material/check_circle:")
            else:
                st.error(f"**Not quite.** The answer is **{q['options'][q['answer']]}**"
                         + ("" if q["ask_term"] else f" ({t.term})") + f".  \n{t.term}: {t.definition}",
                         icon=":material/cancel:")
            last = qz["i"] + 1 >= total
            st.button("See my results" if last else "Next question", icon=":material/arrow_forward:",
                      type="primary", key=f"qz_next_{qz['i']}", on_click=_next)
    if st.button("Stop this quiz", icon=":material/stop:", type="tertiary", key="qz_stop",
                 help="Leave without saving a score. Terms you already answered keep their progress."):
        s.qz = None
        st.rerun()
