"""
knowledge_framework.py — STEP 1: the OKF (Organised Knowledge Framework).
=========================================================================

THEORY (for beginners)
----------------------
RAG stands for Retrieval-Augmented Generation: before the AI answers, we
RETRIEVE the right pages from our own documents and give them to it, so it
answers from those pages instead of from memory.

But retrieval only works if we know WHICH documents are allowed. A student on
CIE grade 12 must never be marked with an AQA mark scheme. That is the job of
the OKF — an Organised Knowledge Framework. It is a catalogue that describes
every document with labels ("metadata"):

    board   = CIE            grade   = 13         subject = business
    type    = mark_schemes   syllabus = 9609      session = May/June 2026
    paper   = 11  (paper 1, variant 1)

The labels come from two places:
  1. The FOLDER the file sits in:  curicullum/<board>/grade-<N>/<subject>/<type>/
  2. The FILE NAME, decoded by a per-board "parser" (e.g. 9609_s26_ms_11).

With those labels we can answer questions like "give me every CIE mark scheme
for grade 13 AND BELOW" — which is how later grades see earlier content.

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    config.py ──► knowledge_framework.py (you are here)
                      │  build_catalogue()  scans the folders → Catalogue
                      │  Catalogue.in_scope(board, grade)  → the allowed Documents
                      ▼
                  chunker.py   reads each Document's Markdown text and cuts it up
                  retriever.py asks the Catalogue which Documents are in scope
                  app.py       uses Catalogue.boards()/grades()/tree() for menus
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

from config import CURRICULUM_DIR, DEFAULT_SUBJECT, DOC_TYPES, EXAM_BOARD_NAMES


# ---------------------------------------------------------------------------
# 1. THE DOCUMENT RECORD — one entry in the catalogue
# ---------------------------------------------------------------------------
# A "dataclass" is a quick way to make a class that mainly stores values.
# frozen=True means a Document cannot be changed after it is created, which
# lets us safely use it as a dictionary key and cache it.
@dataclass(frozen=True)
class Document:
    board: str                 # exam board folder name, e.g. "CIE"
    grade: int                 # e.g. 13
    subject: str               # e.g. "business"
    doc_type: str              # folder name, e.g. "mark_schemes"
    stem: str                  # file name without extension or " (1)" copies
    markdown_path: Optional[Path]   # the .md text the app reads (None = not converted yet)
    pdf_path: Optional[Path]        # the original PDF, for the "open original" button
    # The fields below are decoded from the file name when the board has a parser.
    syllabus: Optional[str] = None  # e.g. "9609"
    session: Optional[str] = None   # e.g. "May/June"
    year: Optional[int] = None      # e.g. 2026
    paper: Optional[str] = None     # e.g. "11" = paper 1, variant 1
    code: Optional[str] = None      # e.g. "qp" question paper, "in" insert (case study)

    # @property makes a method look like a normal attribute: doc.paper_key
    @property
    def paper_key(self) -> Optional[str]:
        """A shared ID that links a question paper to its mark scheme.

        9609_s26_qp_11 and 9609_s26_ms_11 both become "9609-May/June-2026-11",
        so retriever.py can find the question paper that matches a mark scheme.
        The document code (qp / ms / in) is left OUT on purpose: it says WHAT
        the file is, not WHICH exam it belongs to. So 9609_s26_qp_31 and its
        case study 9609_s26_in_31 also share one key, while 9609_s26_in_32
        (another variant) or 9609_s25_in_31 (another year) never do.
        """
        if self.syllabus and self.session and self.year and self.paper:
            return f"{self.syllabus}-{self.session}-{self.year}-{self.paper}"
        return None

    @property
    def board_name(self) -> str:
        return EXAM_BOARD_NAMES.get(self.board, self.board)

    @property
    def title(self) -> str:
        """A human-readable title, used in the Library and in 'sources used'."""
        if self.syllabus and self.session and self.year:
            label = DOC_TYPES.get(self.doc_type, (self.doc_type,))[0].rstrip("s")
            paper = f" · Paper {self.paper[0]} (variant {self.paper[1:]})" if self.paper and len(self.paper) > 1 else (
                f" · Paper {self.paper}" if self.paper else "")
            return f"{self.syllabus} {self.session} {self.year}{paper} — {label}"
        return self.stem.replace("_", " ")

    @property
    def is_readable(self) -> bool:
        """True when a Markdown version exists, so the app can read its text."""
        return self.markdown_path is not None

    def read_text(self) -> str:
        """Load the Markdown text. Called by chunker.py and app.py."""
        if not self.markdown_path:
            return ""
        return self.markdown_path.read_text(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------------------
# 2. FILE-NAME PARSERS — one per exam board (easy to extend)
# ---------------------------------------------------------------------------
# Each board names its files differently. A parser takes a file stem and
# returns the labels it can work out, as a dictionary.
#
# Cambridge (CIE) pattern:   9609 _ s26 _ ms _ 11
#                            │      │ │    │    └ paper 1, variant 1 (optional:
#                            │      │ │    │      examiner reports have none)
#                            │      │ │    └ document code: qp / ms / er / in …
#                            │      │ └ year 2026
#                            │      └ s = May/June, m = Feb/March, w = Oct/Nov
#                            └ syllabus code
_CIE_PATTERN = re.compile(r"^(\d{4})_([smw])(\d{2})_([a-z]{2})(?:_(\d{1,2}))?$")
_CIE_SESSIONS = {"s": "May/June", "m": "February/March", "w": "October/November"}


def parse_cambridge_filename(stem: str) -> Dict[str, object]:
    match = _CIE_PATTERN.match(stem)
    if not match:
        return {}  # unknown pattern: the document still works, just with fewer labels
    syllabus, season, yy, code, paper = match.groups()
    return {
        "syllabus": syllabus,
        "session": _CIE_SESSIONS[season],
        "year": 2000 + int(yy),
        "paper": paper,
        "code": code,
    }


# To support another board's naming scheme, write a parser like the one above
# and register it here. Boards without a parser fall back to folder labels only.
FILENAME_PARSERS: Dict[str, Callable[[str], Dict[str, object]]] = {
    "CIE": parse_cambridge_filename,
}


# Which document code belongs in which folder. A file only counts as, e.g.,
# a case study when it sits in case_study/ AND its name says "in". This stops
# a misfiled document (a question paper dropped into case_study/) from being
# handed to the AI as the wrong kind of context.
FOLDER_CODES: Dict[str, str] = {
    "past_papers": "qp",
    "case_study": "in",
    "mark_schemes": "ms",
    "examiner_reports": "er",
}


def clean_stem(stem: str) -> str:
    """Remove download-copy suffixes: '9609_s26_qp_21 (1)' → '9609_s26_qp_21'."""
    return re.sub(r"\s*\(\d+\)$", "", stem).strip()


# ---------------------------------------------------------------------------
# 3. THE CATALOGUE — every Document, plus ways to ask questions about them
# ---------------------------------------------------------------------------
@dataclass
class Catalogue:
    documents: List[Document] = field(default_factory=list)

    def boards(self) -> List[str]:
        """Every board that has at least one folder (used for the board menu)."""
        return sorted({d.board for d in self.documents} | set(_board_folders()), key=str.lower)

    def grades(self, board: str) -> List[int]:
        """Every grade folder that exists for a board (used for the grade menu)."""
        return sorted(_grade_folders(board))

    def in_scope(self, board: str, grade: int, subject: str = DEFAULT_SUBJECT,
                 doc_types: Optional[tuple] = None) -> List[Document]:
        """THE KEY OKF RULE: same board + same subject + this grade OR EARLIER.

        "grade <= chosen grade" is what lets a grade-13 student use grade-10,
        11 and 12 material, while a grade-10 student never sees grade-13 work.
        retriever.py calls this before searching, so the search can only ever
        find documents from the right board and grade range.
        """
        return [
            d for d in self.documents
            if d.board == board and d.subject == subject and d.grade <= grade
            and (doc_types is None or d.doc_type in doc_types)
        ]

    def find_by_paper_key(self, paper_key: str, doc_type: str, scope: List[Document]) -> Optional[Document]:
        """Find, e.g., the question paper or case study that belongs to a mark scheme.

        A match needs ALL of: the same paper key (syllabus, session, year,
        paper and variant), the right folder (doc_type), and the document code
        that folder expects (qp in past_papers, in in case_study).
        """
        expected_code = FOLDER_CODES.get(doc_type)
        for d in scope:
            if (d.doc_type == doc_type and d.paper_key == paper_key and d.is_readable
                    and (expected_code is None or d.code in (None, expected_code))):
                return d
        return None

    def exam_set(self, document: Document, scope: List[Document]) -> Dict[str, Optional[Document]]:
        """Every document of the same exam as `document`, one per folder.

        For 9609_s26_ms_31 this gives the mark scheme, the question paper
        (past_papers/9609_s26_qp_31) and the case study
        (case_study/9609_s26_in_31). A folder with no matching file gives None.
        """
        if not document.paper_key:
            return {doc_type: None for doc_type in FOLDER_CODES}
        return {doc_type: self.find_by_paper_key(document.paper_key, doc_type, scope)
                for doc_type in FOLDER_CODES}

    def tree(self, board: str, grade: int, subject: str = DEFAULT_SUBJECT) -> Dict[int, Dict[str, List[Document]]]:
        """Nested view for the Library screen: grade → doc type → documents.

        Uses in_scope(), so the Library shows the chosen grade AND every
        earlier grade, newest grade first.
        """
        result: Dict[int, Dict[str, List[Document]]] = {}
        for d in self.in_scope(board, grade, subject):
            result.setdefault(d.grade, {}).setdefault(d.doc_type, []).append(d)
        for by_type in result.values():
            for docs in by_type.values():
                docs.sort(key=lambda d: (-(d.year or 0), d.session or "", d.paper or "", d.stem))
        return dict(sorted(result.items(), reverse=True))


# ---------------------------------------------------------------------------
# 4. BUILDING THE CATALOGUE — scanning the folders
# ---------------------------------------------------------------------------
_GRADE_FOLDER = re.compile(r"^grade-(\d+)$")


def _board_folders() -> List[str]:
    if not CURRICULUM_DIR.exists():
        return []
    return [p.name for p in CURRICULUM_DIR.iterdir() if p.is_dir() and not p.name.startswith(".")]


def _grade_folders(board: str) -> List[int]:
    board_dir = CURRICULUM_DIR / board
    if not board_dir.exists():
        return []
    grades = []
    for p in board_dir.iterdir():
        match = _GRADE_FOLDER.match(p.name)
        if p.is_dir() and match:
            grades.append(int(match.group(1)))
    return grades


def build_catalogue(root: Path = CURRICULUM_DIR) -> Catalogue:
    """Walk curicullum/<board>/grade-<N>/<subject>/<doc_type>/<file> and
    turn every PDF/Markdown file into a Document.

    A PDF and its Markdown twin become ONE Document (the Markdown is what we
    read; the PDF is what a student can open). app.py calls this once and
    caches the result; pressing "Refresh library" calls it again, which is how
    newly added files appear without restarting the app.
    """
    # Group files by (folder, cleaned stem) so "x.pdf" and "x (1).md" pair up.
    groups: Dict[tuple, Dict[str, Path]] = {}
    for path in sorted(root.glob("*/grade-*/*/*/*")):
        if not path.is_file() or path.suffix.lower() not in (".pdf", ".md"):
            continue
        doc_type_dir = path.parent
        key = (doc_type_dir, clean_stem(path.stem))
        groups.setdefault(key, {})[path.suffix.lower()] = path

    documents = []
    for (doc_type_dir, stem), files in groups.items():
        # Read the labels from the folder names (…/<board>/grade-<N>/<subject>/<type>).
        subject_dir = doc_type_dir.parent
        grade_dir = subject_dir.parent
        board_dir = grade_dir.parent
        grade_match = _GRADE_FOLDER.match(grade_dir.name)
        if not grade_match:
            continue
        # Then add whatever the board's file-name parser can decode.
        parser = FILENAME_PARSERS.get(board_dir.name, lambda _stem: {})
        documents.append(Document(
            board=board_dir.name,
            grade=int(grade_match.group(1)),
            subject=subject_dir.name,
            doc_type=doc_type_dir.name,
            stem=stem,
            markdown_path=files.get(".md"),
            pdf_path=files.get(".pdf"),
            **parser(stem),
        ))
    return Catalogue(documents=documents)
