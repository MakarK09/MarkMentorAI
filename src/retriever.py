"""
retriever.py — STEP 3: finding the right chunks (the "R" in RAG).
=================================================================

THEORY (for beginners)
----------------------
"Retrieval" means: given what the student wrote, find the few pieces of our
documents that are most relevant. This app does it in two layers:

  LAYER 1 — FILTER with the OKF (knowledge_framework.py).
      Only documents from the student's exam board and their grade (or an
      earlier grade) are even considered. This is a hard rule, not a guess.

  LAYER 2 — RANK with BM25 (a classic search-engine formula).
      BM25 gives each chunk a score based on shared words:
        • a word that appears in the query AND the chunk adds to the score;
        • rare words ("buffer", "elasticity") count far more than common
          ones ("the", "business"), because they say more about the topic;
        • repeating a word helps, but less and less each time; and
        • long chunks are slightly penalised, so they don't win just by being long.
      The highest-scoring chunks are the ones we hand to the AI.

  SHORTCUT — If the student picked the exact paper and question number, we
      skip ranking and take that question's chunk directly. Exact beats
      "probably right", so the app encourages students to pick it.

Why BM25 and not "embeddings" (AI-made meaning vectors)? BM25 needs no extra
paid service, runs instantly on a laptop, and exam questions share very
specific vocabulary with their mark schemes ("labour turnover", "gearing
ratio"), which is exactly what word matching is good at. The Retriever class
is the only place that knows how ranking works, so it can be swapped for
embeddings later without touching any other file.

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    knowledge_framework.Catalogue.in_scope()  ──► which documents are allowed
    chunker.chunk_document()                   ──► those documents as chunks
            │
            ▼
    retriever.py (you are here)
        Retriever.retrieve(...)  ──► RetrievalResult (the evidence pack)
            │
            ▼
    marker.py turns the RetrievalResult into the AI prompt
    app.py    shows RetrievalResult.sources to the student ("sources used")
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from rank_bm25 import BM25Okapi

from chunker import GRID_HEADING, Chunk, chunk_document, normalise_question_id
from config import (CONTEXT_DOC_TYPES, INCLUDE_GENERAL_GUIDANCE, MAX_CASE_STUDY_CHARS,
                    MAX_QUESTION_PAPER_CHARS, PAPERS_WITH_SEPARATE_CASE_STUDY,
                    TOP_K_EXAMINER_REPORT, TOP_K_MARK_SCHEME)
from knowledge_framework import Catalogue, Document


# ---------------------------------------------------------------------------
# 1. TURNING TEXT INTO WORDS ("tokenising")
# ---------------------------------------------------------------------------
# BM25 compares lists of words. We lower-case everything, keep only letters
# and numbers, and drop very common words that carry no meaning ("stop words").
_STOP_WORDS = set("""
a an and are as at be been but by can could do does for from had has have how i if in
into is it its may might more most of on one or our should so that the their them then
there these they this to two was we were what when which who why will with would you your
""".split())


def tokenise(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP_WORDS and len(w) > 1]


# How much more a match on the question wording counts than a match anywhere
# in the chunk (see Retriever._rank).
HEADING_WEIGHT = 2.0


def _scale(scores) -> List[float]:
    """Divide every score by the highest one, so the best becomes 1.0."""
    top = max(scores) if len(scores) else 0
    return [s / top for s in scores] if top > 0 else [0.0 for _ in scores]


# Lines that are only answer space ("..........") or unreadable symbols.
# A paper 3 question paper is mostly these, so they are removed before the
# text is capped, or the cap would keep dots and cut off real questions.
_FILLER_LINE = re.compile(r"^[\s.\u2026_\ufffd]*$")
_DOT_RUN = re.compile(r"\.{5,}[ \t]*")


def context_text(doc: Document) -> str:
    """A question paper or case study as the AI should read it: without the
    dotted answer lines and with runs of blank lines squeezed to one."""
    text = _DOT_RUN.sub("", doc.read_text())   # "......... [8]" -> "[8]": the marks stay
    lines = ["" if _FILLER_LINE.match(line) else line for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def needs_separate_case_study(doc: Document) -> bool:
    """True for a paper whose case study is a separate insert (9609 paper 3)."""
    return bool(doc.syllabus and doc.paper
                and doc.paper[0] in PAPERS_WITH_SEPARATE_CASE_STUDY.get(doc.syllabus, ()))


def missing_context(doc: Document, exam: Dict[str, Optional[Document]]) -> List[str]:
    """Plain-language notes about context documents that are not in the library."""
    if not doc.paper_key:
        return []
    exam_name = f"{doc.syllabus} {doc.session} {doc.year} paper {doc.paper[0]} variant {doc.paper[1:] or '-'}"
    stem = f"{doc.syllabus}_{doc.stem.split('_')[1]}_{{code}}_{doc.paper}"
    notes = []
    if exam.get("past_papers") is None:
        notes.append(f"The question paper for {exam_name} ({stem.format(code='qp')}) is not in the library yet.")
    if needs_separate_case_study(doc) and exam.get("case_study") is None:
        notes.append(f"The case study for {exam_name} ({stem.format(code='in')}) is not in the library yet.")
    return notes


# ---------------------------------------------------------------------------
# 2. THE EVIDENCE PACK — everything retrieval found, ready for marker.py
# ---------------------------------------------------------------------------
@dataclass
class RetrievalResult:
    question_chunks: List[Chunk] = field(default_factory=list)   # mark-scheme answers per question
    general_chunks: List[Chunk] = field(default_factory=list)    # level grids / marking principles
    report_chunks: List[Chunk] = field(default_factory=list)     # examiner-report advice
    context_documents: List[Tuple[Document, str]] = field(default_factory=list)  # question paper / insert text
    missing_context: List[str] = field(default_factory=list)  # e.g. "the case study … is not in the library yet"
    exact_match: bool = False   # True when the student picked the exact question

    @property
    def found_anything(self) -> bool:
        return bool(self.question_chunks)

    @property
    def sources(self) -> List[str]:
        """Readable list of every source used — shown in the app for transparency."""
        items = [f"{c.document.title} — Question {c.question}" for c in self.question_chunks]
        items += [f"{c.document.title} — general marking guidance" for c in self.general_chunks]
        items += [f"{c.document.title}" + (f" — Question {c.question}" if c.question else "")
                  for c in self.report_chunks]
        items += [f"{d.title} (question context)" for d, _ in self.context_documents]
        return list(dict.fromkeys(items))  # remove duplicates, keep order


# ---------------------------------------------------------------------------
# 3. THE RETRIEVER
# ---------------------------------------------------------------------------
class Retriever:
    def __init__(self, catalogue: Catalogue):
        self.catalogue = catalogue
        # BM25 indexes per (board, grade, doc_type), built the first time they
        # are needed and then reused — building them is the slow part.
        self._indexes: Dict[tuple, tuple] = {}

    # -- helpers ------------------------------------------------------------
    def _chunks(self, board: str, grade: int, doc_type: str, kinds: Tuple[str, ...]) -> List[Chunk]:
        """LAYER 1: every chunk of the allowed documents (OKF filter)."""
        docs = self.catalogue.in_scope(board, grade, doc_types=(doc_type,))
        return [c for d in docs for c in chunk_document(d) if c.kind in kinds]

    def _index(self, board: str, grade: int, doc_type: str, kinds: Tuple[str, ...]):
        """Two indexes over the same chunks:
        • full:    every word of the chunk (question + indicative content)
        • heading: only the chunk's first line, which for a mark-scheme
                   question IS the question as printed on the exam paper
        """
        key = (board, grade, doc_type, kinds)
        if key not in self._indexes:
            chunks = self._chunks(board, grade, doc_type, kinds)
            # BM25Okapi needs at least one document, so an empty scope gets no index.
            # The mark grid attached to a question (see chunker.py) is left OUT
            # of the search: grids repeat the same wording across many
            # questions, so they would blur which question is which.
            full = BM25Okapi([tokenise(c.text.split(GRID_HEADING)[0]) for c in chunks]) if chunks else None
            heading = BM25Okapi([tokenise(c.question_preview) or ["_"] for c in chunks]) if chunks else None
            self._indexes[key] = (full, heading, chunks)
        return self._indexes[key]

    def _rank(self, board: str, grade: int, doc_type: str, kinds: Tuple[str, ...],
              query: str, top_k: int, keep=lambda c: True, heading_query: str = "") -> List[Chunk]:
        """LAYER 2: score every chunk with BM25 and return the best top_k.

        Long mark schemes list many example answers, so a chunk can win on
        "full" just by mentioning lots of words. When we know the question
        text (heading_query), we also score it against each chunk's heading
        (the question itself) and add the two scores together. Each score is
        divided by its own maximum first, so both count on the same 0–1 scale,
        and the heading counts double because it is the more precise signal.
        """
        full, heading, chunks = self._index(board, grade, doc_type, kinds)
        words = tokenise(query)
        if full is None or not words:
            return []
        scores = _scale(full.get_scores(words))
        heading_words = tokenise(heading_query)
        if heading_words:
            scores = [s + HEADING_WEIGHT * h for s, h in zip(scores, _scale(heading.get_scores(heading_words)))]
        ranked = sorted(zip(scores, range(len(chunks))), reverse=True)
        return [chunks[i] for score, i in ranked if score > 0 and keep(chunks[i])][:top_k]

    # -- what the app uses ----------------------------------------------------
    def mark_schemes(self, board: str, grade: int) -> List[Document]:
        """Mark schemes the student may choose from (for the optional menu in app.py)."""
        docs = self.catalogue.in_scope(board, grade, doc_types=("mark_schemes",))
        docs = [d for d in docs if d.is_readable]
        return sorted(docs, key=lambda d: (-(d.year or 0), d.session or "", d.paper or "", d.stem))

    def retrieve(self, board: str, grade: int, question_text: str, answer_text: str,
                 mark_scheme: Optional[Document] = None, question_id: Optional[str] = None) -> RetrievalResult:
        """Build the evidence pack for one student answer.

        Called by app.py when the student presses "Mark my answer". Its result
        goes straight into marker.mark_answer().
        """
        result = RetrievalResult()
        wanted = normalise_question_id(question_id) if question_id else None

        # --- A. Find the mark-scheme question(s) ---------------------------
        if mark_scheme is not None and wanted:
            # SHORTCUT: the student told us exactly which question it is.
            result.question_chunks = [c for c in chunk_document(mark_scheme)
                                      if c.kind == "question" and c.question == wanted]
            result.exact_match = bool(result.question_chunks)
        if not result.question_chunks:
            # The question text is the best clue, so it is repeated to count
            # double; the answer adds the topic vocabulary the student used.
            query = f"{question_text}\n{question_text}\n{answer_text}"

            # Respect whatever the student DID tell us (paper only, or number only).
            def keep(c: Chunk) -> bool:
                return ((mark_scheme is None or c.document == mark_scheme)
                        and (wanted is None or c.question == wanted))

            result.question_chunks = self._rank(board, grade, "mark_schemes", ("question",),
                                                query, TOP_K_MARK_SCHEME, keep, heading_query=question_text)

        if not result.question_chunks:
            return result  # nothing relevant: marker.py will NOT guess a mark

        # --- B. Add the general guidance (level grids) of those mark schemes
        # Skipped for a small local model (INCLUDE_GENERAL_GUIDANCE is False
        # when LLM_PROVIDER is "ollama"): the guidance is ~18,000 characters,
        # and each question chunk already carries its own mark grid.
        if INCLUDE_GENERAL_GUIDANCE:
            used_docs = list(dict.fromkeys(c.document for c in result.question_chunks))
            result.general_chunks = [c for d in used_docs for c in chunk_document(d) if c.kind == "general"]

        # --- C. Add examiner-report advice for the same exam session --------
        best = result.question_chunks[0]
        same_session = lambda c: (c.document.syllabus == best.document.syllabus
                                  and c.document.session == best.document.session
                                  and c.document.year == best.document.year)
        report_query = f"{best.question_preview}\n{question_text}"
        result.report_chunks = self._rank(board, grade, "examiner_reports", ("report",),
                                          report_query, TOP_K_EXAMINER_REPORT, same_session)

        # --- D. Add the question paper and its case study for context --------
        # Both are found by the SAME paper key as the mark scheme, each in its
        # own folder: ms_31 -> past_papers/qp_31 and case_study/in_31. A
        # different variant, session or year never matches (see
        # knowledge_framework.Document.paper_key).
        scope = self.catalogue.in_scope(board, grade, doc_types=CONTEXT_DOC_TYPES)
        exam = self.catalogue.exam_set(best.document, scope)
        for doc_type in CONTEXT_DOC_TYPES:
            doc = exam.get(doc_type)
            if doc:
                limit = MAX_CASE_STUDY_CHARS if doc_type == "case_study" else MAX_QUESTION_PAPER_CHARS
                result.context_documents.append((doc, context_text(doc)[:limit]))
        result.missing_context = missing_context(best.document, exam)
        return result
