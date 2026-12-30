"""
views/add_content.py — "Add & manage content": grow the library without coding.
================================================================================

The app learns from FOLDERS (see knowledge_framework.py). Adding content still
means exactly what it always did:

    put a PDF in curicullum/<board>/grade-<N>/<subject>/<type>/
      ─► convert it to text      (convert_pdfs_to_markdown.convert)
      ─► refresh the catalogue   (shared.refresh_library)

This page just makes those steps easy:

    "Add new content" dialog   choose board, grade, subject and type from menus,
                               drop the PDFs in; each file is checked (is it a
                               PDF? does its name follow the board's pattern?
                               does it match the chosen type? is it already
                               there?), then SAVED INTO THAT FOLDER and, if
                               wanted, converted straight away.
    Overview cards + actions   real counts from the catalogue: ready, waiting
                               to be converted, reference-only. "Convert" and
                               "Refresh" are the same functions as before.
    Resources table            every document with its board, grade, type,
                               status and date added; search, filters, sorting;
                               click a row for its actions (download, convert,
                               preview).
    Help                       the detailed folder and naming rules, folded away.
"""

import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

from config import ACTIVE_BOARDS, CURRICULUM_DIR, DEFAULT_SUBJECT, DOC_TYPES
from convert_pdfs_to_markdown import TARGET_FOLDERS, convert, find_pdfs
from knowledge_framework import FILENAME_PARSERS, Document, clean_stem
from views.shared import board_label, current_user, get_catalogue, refresh_library
from views.theme import card_head, empty_state, page_header, stat_card, status_pill

# Only these folders are converted to text (convert_pdfs_to_markdown.TARGET_FOLDERS).
# Textbooks are converted so they can be read and searched in the Library;
# specifications stay PDF-only. Neither is ever used for marking.
CONVERTIBLE = set(TARGET_FOLDERS)
# Cambridge document codes ─► the folder they belong in (used to warn about mix-ups).
CODE_TO_TYPE = {"ms": "mark_schemes", "qp": "past_papers", "er": "examiner_reports", "in": "case_study"}
# Safe file names: letters, numbers, spaces, _ - . ( ) and a .pdf ending.
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _().-]{0,120}\.pdf$", re.IGNORECASE)
ALL = "all"   # the "no filter" choice in the resource filters
STATUS = {"ready": ("Ready", "success"), "pending": ("Needs converting", "warning"),
          "reference": ("Reference PDF", "neutral")}


# ---------------------------------------------------------------------------
# Facts about documents (all read from the catalogue and the files on disk)
# ---------------------------------------------------------------------------
def status_of(doc: Document) -> str:
    if doc.is_readable:
        return "ready"
    if doc.pdf_path and doc.doc_type in CONVERTIBLE:
        return "pending"
    return "reference"


def added_on(doc: Document) -> Optional[datetime]:
    path = doc.pdf_path or doc.markdown_path
    return datetime.fromtimestamp(path.stat().st_mtime) if path and path.exists() else None


def type_label(doc_type: str) -> str:
    return DOC_TYPES.get(doc_type, (doc_type.replace("_", " ").capitalize(),))[0]


def pending_pdfs() -> list:
    """Every PDF in a convertible folder that has no .md text yet (as before)."""
    return [p for p in find_pdfs(CURRICULUM_DIR) if not p.with_suffix(".md").exists()]


def convert_with_progress(pdfs: list) -> Tuple[int, List[str]]:
    """Convert PDFs one by one with a progress bar. Returns (converted, failures)."""
    bar = st.progress(0.0)
    done, failed = 0, []
    for i, pdf in enumerate(pdfs, start=1):
        bar.progress((i - 1) / len(pdfs), text=f"Converting {pdf.name} ({i} of {len(pdfs)})…")
        try:
            convert(pdf)
            done += 1
        except Exception as error:  # a damaged PDF shouldn't stop the others
            failed.append(f"{pdf.name}: {error}")
    bar.progress(1.0, text="Finished")
    return done, failed


# ---------------------------------------------------------------------------
# Upload: check each file, then save it into the right folder
# ---------------------------------------------------------------------------
def _code_of(file_name: str) -> Optional[str]:
    """The document code in a Cambridge-style name: '9609_s26_ms_11.pdf' → 'ms'."""
    parts = clean_stem(file_name.rsplit(".", 1)[0]).split("_")
    return parts[2].lower() if len(parts) > 2 else None


def check_upload(name: str, data: bytes, board: str, doc_type: str, folder) -> Tuple[str, str, str]:
    """(state, recognised_as, message) for one uploaded file.
    state: 'ok' (save), 'warn' (save, with a note) or 'error' (won't be saved)."""
    if not SAFE_NAME.match(name):
        return "error", "—", "Use only letters, numbers, spaces, _ - ( ) and a .pdf ending."
    if not data.startswith(b"%PDF"):
        return "error", "—", "This file isn't a valid PDF."
    stem = clean_stem(name[:-4])
    parser = FILENAME_PARSERS.get(board)
    info = parser(stem) if parser else {}
    recognised = (f"{info['syllabus']} · {info['session']} {info['year']}"
                  + (f" · Paper {info['paper'][0]} v{info['paper'][1:]}" if info.get("paper") and len(info["paper"]) > 1
                     else "")) if info else "—"
    if (folder / f"{stem}.pdf").exists():
        return "exists", recognised, "Already in the library."
    if parser and not info:
        return "warn", recognised, ("Name not recognised (e.g. 9609_s26_ms_11.pdf). It will still be added, "
                                    "but can't be linked to its question paper or mark scheme.")
    code = _code_of(name) if parser else None
    if code in CODE_TO_TYPE and CODE_TO_TYPE[code] != doc_type:
        return "warn", recognised, (f"The name says “{code}” ({type_label(CODE_TO_TYPE[code])}), but you chose "
                                    f"{type_label(doc_type)}. Check the type.")
    return "ok", recognised, "Ready to add."


@st.dialog("Add new content", width="large")
def upload_dialog() -> None:
    catalogue = get_catalogue()
    st.caption("Drop the PDFs in, check where they belong, then add them. They're saved into the library's "
               "folders, exactly as if you'd copied them there yourself.")
    boards = sorted(catalogue.boards(), key=lambda b: (b not in ACTIVE_BOARDS, board_label(b)))
    if not boards:
        st.error("No exam board folders were found in the curriculum folder.", icon=":material/error:")
        return
    files = st.file_uploader("PDF files *", type=["pdf"], accept_multiple_files=True, key="up_files",
                             help="Keep the exam board's own file names, e.g. 9609_s26_ms_11.pdf.")
    # Smart default: if the file names say what they are (e.g. all "_ms_"),
    # pre-select that type, unless the user has already chosen one.
    implied = {CODE_TO_TYPE.get(_code_of(f.name)) for f in files or []} - {None}
    if len(implied) == 1 and not st.session_state.get("up_type_touched"):
        st.session_state.up_type = implied.pop()
    a, b = st.columns(2)
    board = a.selectbox("Exam board *", boards, key="up_board",
                        format_func=lambda x: board_label(x) + ("" if x in ACTIVE_BOARDS else " (coming soon)"),
                        help="Boards marked 'coming soon' aren't offered to students yet.")
    grades = catalogue.grades(board) or [10, 11, 12, 13]
    user = current_user()
    grade = b.selectbox("Grade *", grades, key="up_grade", format_func=lambda g: f"Grade {g}",
                        index=grades.index(user.grade) if user and user.grade in grades else len(grades) - 1,
                        help="Students in this grade AND every later grade will see these files.")
    a, b = st.columns(2)
    a.selectbox("Subject", [DEFAULT_SUBJECT], format_func=str.capitalize, disabled=True, key="up_subject",
                help="Business is the only subject for now.")
    doc_type = b.selectbox("Resource type *", list(DOC_TYPES), key="up_type", format_func=type_label,
                           on_change=lambda: st.session_state.update(up_type_touched=True),
                           help="Mark schemes and examiner reports are what the marker learns from; past papers "
                                "and case studies give it the question's context.")
    folder = CURRICULUM_DIR / board / f"grade-{grade}" / DEFAULT_SUBJECT / doc_type
    st.caption(f":material/folder: Saved to `{folder.relative_to(CURRICULUM_DIR.parent)}`")
    if not files:
        return

    checks = []
    for f in files:
        data = f.getvalue()
        state, recognised, message = check_upload(f.name, data, board, doc_type, folder)
        checks.append((f, data, state, recognised, message))
    icons = {"ok": "✅ Ready", "warn": "⚠️ Check", "error": "⛔ Can't add", "exists": "↺ Already added"}
    st.dataframe(pd.DataFrame({
        "File": [c[0].name for c in checks],
        "Recognised as": [c[3] for c in checks],
        "Check": [icons[c[2]] for c in checks],
        "Note": [c[4] for c in checks],
    }), hide_index=True, width="stretch",
        column_config={"Note": st.column_config.TextColumn(width="large")})

    replace = False
    if any(c[2] == "exists" for c in checks):
        replace = st.toggle("Replace files that are already in the library", key="up_replace")
    convertible = doc_type in CONVERTIBLE
    convert_now = st.toggle("Convert to text now, so the marker can read them", value=convertible,
                            disabled=not convertible, key="up_convert",
                            help=None if convertible else f"{type_label(doc_type)} stay as PDFs for reading.")
    to_save = [c for c in checks if c[2] in ("ok", "warn") or (replace and c[2] == "exists")]
    if st.button(f"Add {len(to_save)} file{'s' if len(to_save) != 1 else ''}", type="primary",
                 icon=":material/cloud_upload:", disabled=not to_save, width="stretch", key="up_go"):
        saved, failed = [], []
        with st.status("Adding your files…", expanded=True) as status:
            folder.mkdir(parents=True, exist_ok=True)
            for f, data, *_ in to_save:
                target = folder / f"{clean_stem(f.name[:-4])}.pdf"
                try:
                    target.write_bytes(data)
                    saved.append(target)
                    st.write(f":material/check: Saved {target.name}")
                except OSError as error:
                    failed.append(f"{f.name}: {error}")
            converted = 0
            if convert_now and saved:
                st.write(":material/sync: Converting to text…")
                for pdf in saved:
                    md = pdf.with_suffix(".md")
                    if md.exists() and replace:
                        md.unlink()   # the old text belongs to the replaced PDF
                converted, conv_failed = convert_with_progress(saved)
                failed += conv_failed
            refresh_library()
            status.update(label="Done", state="complete")
        message = f"Added {len(saved)} file{'s' if len(saved) != 1 else ''} to {board_label(board)} Grade {grade}"
        message += f" and converted {converted}." if convert_now else ". Convert them when you're ready."
        st.session_state.content_flash = (message, failed)
        st.rerun()


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def page() -> None:
    catalogue = get_catalogue()
    head, action = st.columns([3, 1], vertical_alignment="bottom")
    with head:
        page_header("Add & manage content",
                    "Manage exam papers, mark schemes and supporting materials for the marker and the library.",
                    eyebrow="Resources")
    if action.button("Add new content", type="primary", icon=":material/add:", width="stretch", key="open_upload"):
        upload_dialog()

    flash = st.session_state.pop("content_flash", None)
    if flash:
        message, failed = flash
        st.toast(message, icon=":material/check_circle:")
        st.success(message, icon=":material/check_circle:")
        if failed:
            st.error("Some files had problems:\n\n" + "\n".join(f"- {f}" for f in failed), icon=":material/error:")

    docs = catalogue.documents
    statuses = {d: status_of(d) for d in docs}
    counts = {k: sum(1 for s in statuses.values() if s == k) for k in STATUS}

    # --- Overview ---------------------------------------------------------------
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        stat_card("folder_open", "Documents", str(len(docs)), f"In {len({d.board for d in docs})} exam board(s)")
    with c2:
        stat_card("check_circle", "Ready to use", str(counts["ready"]), "Converted to text")
    with c3:
        stat_card("pending", "Need converting", str(counts["pending"]),
                  "Press Convert below" if counts["pending"] else "All converted")
    with c4:
        stat_card("menu_book", "Reference PDFs", str(counts["reference"]), "Specifications")

    # --- Processing actions -------------------------------------------------------
    with st.container(border=True):
        text, b1, b2 = st.columns([3, 1.2, 1.2], vertical_alignment="center")
        with text:
            if counts["pending"]:
                card_head("sync_problem", f"{counts['pending']} PDF(s) need converting",
                          "The marker can only read documents once they're converted to text.", gold=True)
            else:
                card_head("task_alt", "Everything is up to date",
                          "All marking documents are converted. Refresh after changing files by hand.")
        if b1.button(f"Convert {counts['pending']} PDF(s)" if counts["pending"] else "Convert new PDFs",
                     type="primary" if counts["pending"] else "secondary", icon=":material/sync:", width="stretch",
                     disabled=not counts["pending"], key="convert_all",
                     help="Converts every PDF that has no text version yet."):
            pdfs = pending_pdfs()
            converted, failed = convert_with_progress(pdfs)
            refresh_library()
            st.session_state.content_flash = (f"Converted {converted} PDF(s). The library has been refreshed.", failed)
            st.rerun()
        if b2.button("Refresh library", icon=":material/refresh:", width="stretch", key="refresh_lib",
                     help="Re-scan the folders after adding, moving or deleting files outside the app."):
            refresh_library()
            st.toast("Library refreshed", icon=":material/refresh:")
            st.rerun()

    # --- Resources table ------------------------------------------------------------
    st.html('<div class="section-title"><h3>All resources</h3></div>')
    if not docs:
        with st.container(border=True):
            empty_state("cloud_upload", "No content yet", "Press “Add new content” to upload your first PDFs.")
        resource_help()
        return
    f1, f2, f3, f4, f5 = st.columns([2.2, 1.3, 1, 1.4, 1.3])
    search = f1.text_input("Search", placeholder="Name or file, e.g. 2026 ms_11", icon=":material/search:",
                           key="res_search")
    board = f2.selectbox("Exam board", [ALL] + sorted({d.board for d in docs}), key="res_board",
                         format_func=lambda b: "All boards" if b == ALL else board_label(b))
    grade = f3.selectbox("Grade", [ALL] + sorted({d.grade for d in docs}), key="res_grade",
                         format_func=lambda g: "All grades" if g == ALL else f"Grade {g}")
    doc_type = f4.selectbox("Type", [ALL] + [t for t in DOC_TYPES if any(d.doc_type == t for d in docs)],
                            key="res_type", format_func=lambda t: "All types" if t == ALL else type_label(t))
    status = f5.selectbox("Status", [ALL] + list(STATUS), key="res_status",
                          format_func=lambda s: "Any status" if s == ALL else STATUS[s][0])
    q = search.lower().strip()
    shown = sorted((d for d in docs
                    if board in (ALL, d.board) and grade in (ALL, d.grade)
                    and doc_type in (ALL, d.doc_type) and status in (ALL, statuses[d])
                    and (not q or q in d.title.lower() or q in d.stem.lower())),
                   key=lambda d: (-(d.year or 0), d.board, -d.grade, d.doc_type, d.stem))
    if not shown:
        with st.container(border=True):
            empty_state("search_off", "No matching resources", "Try a different search or clear the filters.")
        resource_help()
        return
    marks = {"ready": "✅ Ready", "pending": "⏳ Needs converting", "reference": "📘 Reference PDF"}
    table = pd.DataFrame({
        "Name": [d.title for d in shown],
        "File": [d.stem for d in shown],
        "Board": [board_label(d.board) for d in shown],
        "Grade": [d.grade for d in shown],
        "Type": [type_label(d.doc_type) for d in shown],
        "Status": [marks[statuses[d]] for d in shown],
        "Added": [added_on(d) for d in shown],
    })
    event = st.dataframe(
        table, hide_index=True, width="stretch", height=min(38 + 35 * len(shown), 420),
        on_select="rerun", selection_mode="single-row",
        key=f"res_table_{search}_{board}_{grade}_{doc_type}_{status}",
        column_config={
            "Name": st.column_config.TextColumn(width="large"),
            "Grade": st.column_config.NumberColumn(format="%d", width="small"),
            "Added": st.column_config.DatetimeColumn(format="D MMM YYYY", width="small"),
        },
    )
    st.caption(f"{len(shown)} of {len(docs)} documents. Click a row for its actions; click a heading to sort.")
    rows = event.selection.rows
    if rows and rows[0] < len(shown):
        resource_details(shown[rows[0]], statuses[shown[rows[0]]])
    resource_help()


def resource_details(doc: Document, status: str) -> None:
    """The actions panel for the document picked in the table."""
    label, tone = STATUS[status]
    with st.container(border=True, key="card_resource"):
        info, actions = st.columns([3, 1.3], gap="medium")
        with info:
            card_head("description", doc.title, f"{board_label(doc.board)} · Grade {doc.grade} · "
                                                 f"{type_label(doc.doc_type)} · {doc.stem}")
            st.html(status_pill(label, tone) + (
                "&nbsp; " + status_pill("Used for marking", "info") if doc.doc_type in ("mark_schemes",
                                                                                      "examiner_reports") else ""))
        with actions:
            if doc.pdf_path:
                st.download_button("Download PDF", data=doc.pdf_path.read_bytes(), file_name=doc.pdf_path.name,
                                   mime="application/pdf", icon=":material/download:", width="stretch",
                                   key=f"res_dl_{doc.pdf_path}")
            if status == "pending" and st.button("Convert this file", type="primary", icon=":material/sync:",
                                                 width="stretch", key=f"res_conv_{doc.stem}"):
                with st.spinner(f"Converting {doc.pdf_path.name}…"):
                    try:
                        convert(doc.pdf_path)
                        failed = []
                    except Exception as error:
                        failed = [f"{doc.pdf_path.name}: {error}"]
                refresh_library()
                st.session_state.content_flash = (f"Converted {doc.pdf_path.name}." if not failed
                                                  else "Conversion failed.", failed)
                st.rerun()
        if doc.is_readable:
            with st.expander("Preview the converted text", icon=":material/visibility:"):
                with st.container(height=360):
                    st.markdown(doc.read_text()[:20000])


def resource_help() -> None:
    with st.expander("Help: how content is organised", icon=":material/help:"):
        st.markdown(f"""
**Where files live.** Every document sits in a folder that says what it is:
`curicullum/<exam board>/grade-<number>/{DEFAULT_SUBJECT}/<type>/`. The **Add new content** button puts files
there for you. You can also copy files in by hand, then press **Refresh library**.

**Types.** {", ".join(f"`{t}` ({type_label(t)})" for t in DOC_TYPES)}.
Mark schemes and examiner reports are what the marker learns from; past papers and case studies give it the
question's context; textbooks and specifications are only for reading in the Library (never for marking).

**File names.** Keep the board's own names. For Cambridge: `9609_s26_ms_11` = syllabus 9609, May/June 2026,
mark scheme, paper 1 variant 1 (`qp` question paper, `er` examiner report, `in` insert). Matching names are how
a mark scheme is linked to its question paper.

**Grades.** A grade includes every earlier grade, so Grade 13 students also see Grade 12 material.

**Converting.** PDFs are turned into text the app can read. New uploads can be converted straight away;
**Convert** handles any others.

**New exam board?** Create `curicullum/<board>/grade-10` … `grade-13` folders. To decode its file names, add a
parser in `src/knowledge_framework.py` (`FILENAME_PARSERS`) and switch it on in `src/config.py` (`ACTIVE_BOARDS`).
""")
