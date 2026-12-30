"""
question_finder.py — REVERSE SEARCH: find the exam question from the answer.
============================================================================

THE PROBLEM
-----------
Normally a student pastes the question AND their answer, and the retriever
looks the question up. But students often paste only their answer. Then we
search the other way round: "which exam question would THIS answer belong
to?" — and let the student pick theirs from a ranked list.

THEORY (for beginners)
----------------------
1. AN ANSWER USES THE MARK SCHEME'S VOCABULARY. A good answer about niche
   marketing says "less competition", "higher prices", "customer loyalty" —
   exactly the words in that question's indicative content. So we compare the
   answer with every mark-scheme question in scope (OKF: this board, this
   grade and earlier) using three signals:
     • BM25 score       — the same keyword ranking retriever.py uses: rare
                          shared words count most (see retriever.py, theory 2).
     • content coverage — what share of the answer's (rarity-weighted) words
                          appear in that question's mark scheme. A real match
                          covers a lot of the answer; a near-miss covers little.
     • question overlap — what share of the QUESTION's own key words the
                          answer repeats (answers echo the question: "one
                          advantage of labour-intensive operations is…").
   A tiny bit of "stemming" (advantages → advantage) lets these match.

2. ONE QUESTION, MANY PAPERS. Cambridge reuses questions: "Define the term
   labour turnover" appears in several sessions. Showing it five times would
   bury the other options, so identical questions are GROUPED into one result,
   tagged with every session it appeared in. Picking it marks against the most
   recent one.

3. THE MATCH SCORE (the confidence tag). It is ABSOLUTE, not just "best of
   the bunch": an answer with no real match (e.g. an A Level NPV answer when
   only AS mark schemes exist) gets low scores everywhere, so the student is
   told "no close match" instead of being pushed to a wrong question.
       quality = how well this question's mark scheme covers the answer
                 (coverage and question overlap, scaled so a strong real match
                 reaches 100%)
       match % = quality × (0.5 + 0.5 × this result's strength relative to the best)
   ≥ 75% "High", 50–74% "Medium", below 50% "Low" — always shown as a word
   too, never colour alone.

4. THE GRADE TAG. Each result's grade comes from its folder (OKF: always
   right). Separately, grade_keywords.detect_grade() reads the ANSWER and says
   which grade its vocabulary belongs to — e.g. "reads like Grade 13 (A
   Level): NPV, gearing" — which warns a student who chose the wrong grade.

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    views/mark.py (no question typed) ─► QuestionFinder.find(board, grade, answer, hint)
        uses: retriever.Retriever._index()  the cached BM25 index of mark-scheme questions
              grade_keywords.topic_of()     the topic tag of each question
              grade_keywords.detect_grade() the grade the answer reads like
        returns: FindResult (ranked QuestionMatch list + the grade guess)
    views/mark.py shows them as cards; the chosen one becomes the exact
    question for retriever.retrieve() ➜ marker.mark_answer(), as usual.
"""

import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Dict, List, Optional

from chunker import GRID_HEADING, Chunk, question_sort_key
from grade_keywords import GradeGuess, detect_grade, grade_label, topic_of
from retriever import Retriever, _scale, tokenise

# When does a student "leave out" the question? Fewer real words than this.
MIN_QUESTION_WORDS = 4
# How many results to return, and how strong the best one must be to count as
# a "close match" (below it the screen says so plainly).
MAX_RESULTS = 10
CLOSE_MATCH = 0.5
# Scaling for "quality" (theory 3): coverage of this much or more = 100%.
FULL_QUALITY_AT = 0.6
NO_QUALITY_BELOW = 0.15


def question_missing(question: str) -> bool:
    """True when the student didn't really give the question (empty, or just a
    few words like "Q5b" or "question 3")."""
    return len(re.findall(r"[A-Za-z]{2,}", question or "")) < MIN_QUESTION_WORDS


# ---------------------------------------------------------------------------
# 1. TEXT HELPERS
# ---------------------------------------------------------------------------
def _stem(word: str) -> str:
    """Very light stemming so 'advantages' matches 'advantage' and 'costs'
    matches 'cost' (not 'business' → 'busines': words ending -ss are kept)."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _terms(text: str) -> set:
    return {_stem(w) for w in tokenise(text)}


_COMMANDS = r"(Analyse|Explain|Evaluate|Identify|Define|Calculate|Discuss|State|Outline|Assess)"
# Where the question ends and the examiner's guidance begins.
_MARKERS = re.compile(r"^(indicative content|responses may include|answer guidance|ao[1-4]|formula|"
                      r"\d+ marks?\b|award|accept|note:|mark grid|there (are|is) \d|level\b|exemplar|"
                      r"knowledge and understanding|application\b|analysis\b|evaluation\b)", re.IGNORECASE)


@lru_cache(maxsize=None)
def question_text(chunk: Chunk) -> str:
    """The full exam question, readable: the chunk's opening lines up to where
    the marking guidance starts, without Markdown, with glued PDF words split
    ('Analyseoneimpact' → 'Analyse one impact')."""
    lines = []
    for line in chunk.text.split(GRID_HEADING)[0].splitlines():
        clean = re.sub(r"[*_]+", "", line).strip()
        if not clean:
            continue
        # Guidance can also start mid-line ("… operations. THERE ARE 3 MARKS …").
        cut = re.search(r"\s(THERE ARE \d|There are \d|Indicative content|Level\s*$)", clean)
        if cut:
            clean = clean[:cut.start()]
        if _MARKERS.match(clean) or (lines and len(" ".join(lines)) > 350):
            break
        lines.append(clean)
        if cut:
            break
        # The question is complete once the sentence holding its command word
        # ("Calculate …", "Evaluate this view.") has ended.
        joined = " ".join(lines)
        if re.search(_COMMANDS, joined, re.IGNORECASE) and re.search(r"[.?]\s*(\[\d+\])?$", joined):
            break
    text = re.sub(r"\s+", " ", " ".join(lines)).strip()
    text = re.sub(_COMMANDS + r"(one|two|three|the|whether|why|how)(?=[a-z])", r"\1 \2 ", text)
    text = re.sub(_COMMANDS + r"(one|two|three|the|whether|why|how)\b", r"\1 \2", text)
    text = re.sub(r"\b(of|to|for|in|and)(one|two)(?=[a-z]{3,})", r"\1 \2 ", text)
    text = re.sub(r"\b(one|two)(advantage|disadvantage|benefit|limitation|method|way|reason|impact|factor)",
                  r"\1 \2", text)
    text = text.replace("‘ ", "‘").replace(" ’", "’")
    return re.sub(r"\s+", " ", text).strip() or chunk.question_preview


@lru_cache(maxsize=None)
def _group_key(chunk: Chunk) -> str:
    """Identical wording (ignoring case, punctuation, spacing) = same question."""
    return re.sub(r"[^a-z0-9]+", "", question_text(chunk).lower())


# ---------------------------------------------------------------------------
# 2. RESULTS
# ---------------------------------------------------------------------------
@dataclass
class QuestionMatch:
    chunk: Chunk                       # the most recent paper with this question (used for marking)
    also_in: List[Chunk]               # the same question in other papers
    match: float                       # 0–1, the confidence tag (theory 3)
    topic: Optional[str]               # from grade_keywords.topic_of()
    text: str                          # the full, readable question

    @property
    def level(self) -> str:
        return "High" if self.match >= 0.75 else "Medium" if self.match >= 0.5 else "Low"

    @property
    def grade_tag(self) -> str:
        d = self.chunk.document
        return grade_label(d.board, d.grade)

    @staticmethod
    def session_tag(chunk: Chunk) -> str:
        """'May/June 2026 · Paper 1 (variant 1) · Q5(b)'."""
        d = chunk.document
        paper = (f"Paper {d.paper[0]} (variant {d.paper[1:]})" if d.paper and len(d.paper) > 1
                 else f"Paper {d.paper}" if d.paper else d.stem)
        return f"{d.session} {d.year} · {paper} · Q{chunk.question}"


@dataclass
class FindResult:
    matches: List[QuestionMatch] = field(default_factory=list)
    answer_grade: Optional[GradeGuess] = None   # what grade the ANSWER reads like

    @property
    def close_match(self) -> bool:
        return bool(self.matches) and self.matches[0].match >= CLOSE_MATCH


# ---------------------------------------------------------------------------
# 3. THE FINDER
# ---------------------------------------------------------------------------
class QuestionFinder:
    """Created once per app (views/shared.get_finder caches it) on top of the
    shared Retriever, so it reuses the BM25 indexes already built."""

    def __init__(self, retriever: Retriever):
        self.retriever = retriever

    @lru_cache(maxsize=32)
    def _prepared(self, board: str, grade: int):
        """Per scope: the BM25 index, the chunks, and each chunk's word sets
        (computed once, then reused for every search in that scope)."""
        full, _heading, chunks = self.retriever._index(board, grade, "mark_schemes", ("question",))
        bodies = [_terms(c.text.split(GRID_HEADING)[0]) for c in chunks]
        questions = [_terms(question_text(c)) for c in chunks]
        # Rarity weights (IDF) for the stemmed words, from the same chunks.
        n = len(chunks) or 1
        df: Dict[str, int] = {}
        for body in bodies:
            for t in body:
                df[t] = df.get(t, 0) + 1
        idf = {t: max(0.05, math.log((n + 1) / (k + 0.5))) for t, k in df.items()}
        return full, chunks, bodies, questions, idf

    def find(self, board: str, grade: int, answer: str, hint: str = "",
             limit: int = MAX_RESULTS) -> FindResult:
        """Rank the mark-scheme questions in scope by how well they fit the answer.

        `hint` = optional words the student remembers from the question; they
        count double, so a few words can lift the right question to the top.
        """
        # The grade guess looks at EVERY grade of the board (not just up to the
        # chosen one), so it can say "this reads like a later grade".
        result = FindResult(answer_grade=detect_grade(board, answer, self.retriever.catalogue.grades(board)))
        full, chunks, bodies, questions, idf = self._prepared(board, grade)
        if full is None or not answer.strip():
            return result

        # Signal 1: BM25 over the mark-scheme text (scaled so the best = 1).
        bm25 = _scale(full.get_scores(tokenise(f"{answer}\n{hint}\n{hint}")))
        # Signals 2 + 3: coverage of the answer, and overlap with the question.
        answer_terms = _terms(answer) | _terms(hint)
        weight = lambda terms: sum(idf.get(t, 1.0) for t in terms)
        answer_weight = weight(answer_terms) or 1.0
        quality, strength = [], []
        for i, chunk in enumerate(chunks):
            coverage = weight(answer_terms & bodies[i]) / answer_weight
            overlap = weight(answer_terms & questions[i]) / (weight(questions[i]) or 1.0)
            q = 0.6 * coverage + 0.4 * overlap
            quality.append(min(1.0, max(0.0, (q - NO_QUALITY_BELOW) / (FULL_QUALITY_AT - NO_QUALITY_BELOW))))
            strength.append(0.5 * bm25[i] + 0.25 * coverage + 0.25 * overlap)

        # Group identical questions (theory 2): keep the strongest copy's score.
        groups: Dict[str, List[int]] = {}
        for i in sorted(range(len(chunks)), key=lambda i: -strength[i]):
            groups.setdefault(_group_key(chunks[i]), []).append(i)
        best_strength = max(strength) or 1.0
        matches = []
        for indexes in groups.values():
            top = indexes[0]
            match = quality[top] * (0.5 + 0.5 * strength[top] / best_strength)
            # The newest paper is the one used for marking; the rest are "also in".
            copies = sorted((chunks[i] for i in indexes),
                            key=lambda c: (c.document.year or 0, c.document.session or "", c.document.stem),
                            reverse=True)
            matches.append(QuestionMatch(chunk=copies[0], also_in=copies[1:], match=round(min(match, 0.99), 2),
                                         topic=None, text=question_text(copies[0])))
        matches.sort(key=lambda m: (-m.match, question_sort_key(m.chunk.question or "")))
        result.matches = matches[:limit]
        # Topic tags only for the results shown (keyword matching is the slow
        # part): from the question's own words, else from its mark scheme.
        for m in result.matches:
            m.topic = topic_of(board, m.text) or topic_of(board, m.chunk.text.split(GRID_HEADING)[0])
        return result
