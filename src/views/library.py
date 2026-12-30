"""
views/library.py — browse every document for a grade AND earlier grades.
========================================================================

Uses the OKF catalogue (knowledge_framework.Catalogue.tree), which already
applies the "this grade and every earlier grade" rule, and shows one tab per
grade so earlier material is always one click away.
"""

import re

import streamlit as st

from chunker import list_questions
from config import DOC_TYPES
from views.shared import active_boards, board_label, coming_soon_note, current_user, get_catalogue, go
from views.theme import card_head, empty_state, page_header, status_pill


def type_label(doc_type: str) -> str:
    return DOC_TYPES.get(doc_type, (doc_type.replace("_", " ").capitalize(),))[0]


def show_document(doc) -> None:
    """Viewer for one document: download the PDF, read the text, or jump
    straight to one question of a mark scheme."""
    with st.container(border=True, key=f"card_doc_{doc.stem}"):
        card_head("description", doc.title, f"{board_label(doc.board)} · Grade {doc.grade} · {doc.stem}")
        st.html(status_pill("Readable", "success") if doc.is_readable else status_pill("PDF only", "neutral"))
        if doc.pdf_path:
            st.download_button("Download original PDF", icon=":material/download:", data=doc.pdf_path.read_bytes(),
                               file_name=doc.pdf_path.name, mime="application/pdf", key=f"dl_{doc.pdf_path}")
        if not doc.is_readable:
            st.info("This PDF hasn't been converted to text, so it can only be downloaded. Papers, mark schemes, "
                    "reports and textbooks can be converted on **Add & manage content**.", icon=":material/info:")
            return
        questions = list_questions(doc) if doc.doc_type == "mark_schemes" else []
        if questions:
            qid = st.selectbox("Jump to question", [c.question for c in questions], key=f"jump_{doc.stem}",
                               format_func=lambda q: f"Question {q}")
            with st.container(height=320):
                st.text(next(c.text for c in questions if c.question == qid))
        text = doc.read_text()
        # The converter ends every PDF page with a "-----" line, so splitting
        # on it gives us the pages back.
        # Blank pages are kept so "Page 300" here is page 300 of the PDF.
        pages = [p.strip() for p in re.split(r"(?m)^-----$", text)]
        if pages and not pages[-1]:
            pages.pop()   # the text after the last page's "-----" is empty
        if len(pages) <= LONG_DOCUMENT_PAGES:
            with st.expander("Read the whole document", icon=":material/chrome_reader_mode:"):
                with st.container(height=600):
                    st.markdown(text)
            return
        # A long document such as an 834-page textbook would freeze the
        # browser if drawn all at once, so we show PAGES_PER_VIEW pages at a
        # time, with a search box that jumps to the right pages.
        read_long_document(doc, pages)


# Documents longer than this (e.g. textbooks) get the page-by-page reader;
# papers, mark schemes and reports are shorter and are shown whole.
LONG_DOCUMENT_PAGES = 60
# How many pages of a long document are drawn at once.
PAGES_PER_VIEW = 10


def read_long_document(doc, pages) -> None:
    """Page-by-page reader for long documents (see show_document above).

    1. The search box finds every page that contains the words typed.
    2. The section menu lists PAGES_PER_VIEW pages at a time; when searching,
       it lists only the pages that matched.
    3. Only the chosen pages are drawn, so the page stays fast."""
    st.markdown(f"**Read the document** · {len(pages)} pages")
    query = st.text_input("Search this document", key=f"find_{doc.stem}",
                          placeholder="e.g. price elasticity of demand").strip()
    if query:
        words = query.lower().split()
        hits = [i for i, p in enumerate(pages) if all(w in p.lower() for w in words)]
        if not hits:
            st.info(f"No page contains “{query}”. Try fewer or different words.", icon=":material/search_off:")
            return
        st.caption(f"Found on {len(hits)} page{'s' if len(hits) != 1 else ''}.")
        choice = st.selectbox("Page", hits, key=f"hit_{doc.stem}_{query}",
                              format_func=lambda i: f"Page {i + 1}")
        shown = [choice]
    else:
        starts = list(range(0, len(pages), PAGES_PER_VIEW))
        start = st.selectbox("Pages", starts, key=f"section_{doc.stem}",
                             format_func=lambda s: f"Pages {s + 1}–{min(s + PAGES_PER_VIEW, len(pages))}")
        shown = range(start, min(start + PAGES_PER_VIEW, len(pages)))
    with st.container(height=600, border=True):
        for i in shown:
            st.caption(f"Page {i + 1}")
            st.markdown(pages[i] or "*(This page has no text.)*")
            st.divider()


def page() -> None:
    catalogue = get_catalogue()
    user = current_user()
    page_header("Content library", "Past papers, mark schemes, examiner reports and more. Your grade includes "
                "every earlier grade.", eyebrow="Resources")

    boards = active_boards()
    if not boards:
        empty_state("folder_off", "No exam boards yet", "No exam boards are switched on yet.")
        return
    with st.container(border=True):
        c1, c2, c3 = st.columns([2, 1.5, 3])
        board = c1.selectbox("Exam board", boards, format_func=board_label, key="lib_board",
                             index=boards.index(user.board) if user and user.board in boards else 0,
                             help=coming_soon_note() or None)
        grades = catalogue.grades(board)
        if not grades:
            st.info("This exam board has no grade folders yet.")
            return
        grade = c2.selectbox("Your grade", grades, format_func=lambda g: f"Grade {g}", key="lib_grade",
                             index=grades.index(user.grade) if user and user.grade in grades else len(grades) - 1)
        search = c3.text_input("Search titles", placeholder="e.g. 2026, paper 3, mark scheme", key="lib_search",
                               icon=":material/search:")

    tree = catalogue.tree(board, grade)  # OKF: {grade: {doc_type: [documents]}}, newest grade first
    if not tree:
        with st.container(border=True):
            empty_state("folder_open", "Nothing here yet",
                        f"No documents for {board_label(board)} up to grade {grade}. Add some on Add & manage content.")
            if st.button("Add content", icon=":material/cloud_upload:", key="lib_add"):
                go("add")
        return

    tabs = st.tabs([f"Grade {g}" + (" · yours" if g == grade else "") for g in tree])
    q = search.lower()
    for tab, (g, by_type) in zip(tabs, tree.items()):
        with tab:
            types = [t for t in DOC_TYPES if t in by_type] + [t for t in by_type if t not in DOC_TYPES]
            counts = {t: sum(1 for d in by_type[t] if q in d.title.lower() or q in d.stem.lower()) for t in types}
            chosen_type = st.segmented_control(
                "Type", types, default=types[0], key=f"lib_type_{board}_{g}", label_visibility="collapsed",
                format_func=lambda t: f"{type_label(t)} ({counts[t]})") or types[0]
            docs = [d for d in by_type.get(chosen_type, []) if q in d.title.lower() or q in d.stem.lower()]
            if not docs:
                empty_state("search_off", "Nothing matches", "Try another search or document type.")
                continue
            doc = st.selectbox(f"{len(docs)} document(s) · type to search", docs,
                               key=f"lib_doc_{board}_{g}_{chosen_type}",
                               format_func=lambda d: d.title + ("" if d.is_readable else "  · PDF only"))
            show_document(doc)
