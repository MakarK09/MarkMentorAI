"""
views/shared.py — helpers every screen uses.
============================================

• get_catalogue() / get_retriever(): the OKF catalogue and search engine,
  built once and shared by every page and every student (st.cache_resource).
• get_glossary(): the Business vocabulary terms read from the mark schemes.
• PAGES: the page objects app.py creates, so any page can send the student to
  another with st.switch_page(PAGES["mark"]).
• current_user(): who is logged in (or None).
• restore_widget(): keeps form values when a widget is hidden and shown again.
"""

from typing import Dict, List, Optional

import streamlit as st

import database
from chunker import chunk_document
from config import ACTIVE_BOARDS, EXAM_BOARD_NAMES
from glossary import Term, build_glossary
from knowledge_framework import Catalogue, build_catalogue
from question_finder import QuestionFinder
from retriever import Retriever
from views.theme import verdict_badge

# Filled in by app.py, e.g. PAGES["dashboard"] → the dashboard page object.
PAGES: Dict[str, object] = {}


@st.cache_resource
def get_catalogue() -> Catalogue:
    """Pipeline STEP 1 (OKF): scan the curriculum folders once."""
    return build_catalogue()


@st.cache_resource
def get_retriever() -> Retriever:
    """Pipeline STEP 3 (retrieval): the search engine, built on the catalogue."""
    return Retriever(get_catalogue())


@st.cache_resource
def get_finder() -> QuestionFinder:
    """The reverse search (question_finder.py), built on the shared retriever
    so it reuses its BM25 indexes."""
    return QuestionFinder(get_retriever())


@st.cache_resource
def get_glossary() -> List[Term]:
    """Business vocabulary (glossary.py): every term defined in the mark schemes, A→Z."""
    return build_glossary(get_catalogue())


def refresh_library() -> None:
    """Forget cached scans so newly added files appear (Add content page)."""
    get_catalogue.clear()
    get_glossary.clear()
    get_retriever.clear()
    get_finder.clear()
    chunk_document.cache_clear()


def board_label(board: Optional[str]) -> str:
    return EXAM_BOARD_NAMES.get(board, board) if board else "—"


def active_boards() -> List[str]:
    """Boards offered in every menu: those in config.ACTIVE_BOARDS that have a folder."""
    return [b for b in get_catalogue().boards() if b in ACTIVE_BOARDS]


def coming_soon_boards() -> List[str]:
    """Placeholder boards: folders exist but they aren't switched on yet."""
    return [b for b in get_catalogue().boards() if b not in ACTIVE_BOARDS]


def coming_soon_note() -> str:
    """e.g. 'AQA, OCR and Pearson Edexcel are coming soon.' (empty if none)."""
    names = [board_label(b) for b in coming_soon_boards()]
    if not names:
        return ""
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"{listed} {'is' if len(names) == 1 else 'are'} coming soon."


def current_user() -> Optional[database.User]:
    """The logged-in student, re-read from the database so profile edits show at once."""
    user_id = st.session_state.get("user_id")
    return database.get_user(user_id) if user_id else None


def go(page_name: str) -> None:
    """Jump to another page by its name in PAGES."""
    st.switch_page(PAGES[page_name])


def restore_widget(widget_key: str, saved_key: str, options=None) -> None:
    """Streamlit DELETES a widget's value when the widget is not drawn (e.g.
    while the student is on another step). So each widget has its own key
    (e.g. "answer_input") and we keep a saved copy (e.g. "answer"). Before
    drawing the widget, this copies the saved value back in. If the saved
    value is no longer one of the options, it is cleared instead, because a
    choice must be one of the options.
    """
    if widget_key not in st.session_state:
        value = st.session_state.get(saved_key)
        if options is not None and value not in options:
            value = None
        st.session_state[widget_key] = value
    elif options is not None and st.session_state[widget_key] not in options:
        st.session_state[widget_key] = None


def score_verdict(percent: float) -> str:
    """A coloured badge (HTML) that ALWAYS includes words, so colour is never
    the only signal. Show it with st.markdown(..., unsafe_allow_html=True)."""
    return verdict_badge(percent)
