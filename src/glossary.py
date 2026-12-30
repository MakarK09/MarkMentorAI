"""
glossary.py — BUSINESS VOCABULARY: key terms and definitions from the mark schemes.
==================================================================================

THEORY (for beginners)
----------------------
A glossary is only useful for exams if its definitions are the ones EXAMINERS
reward. So we don't write definitions ourselves or ask an AI to invent them:
we read them out of the official mark schemes, exactly like the marker does.

Cambridge mark schemes contain two kinds of "define a term" questions:

  • "Define the term opportunity cost." [2]
        … Indicative content
        • Benefits lost / costs incurred when making a choice (clear definition)
        • Choice of one option over another (partial definition)
    → the "(clear definition)" bullet (or the bullets under "Clear
      understanding 2 marks") is the full-mark definition.

  • "Explain the term supply chain management." [3]
        … AO1 Knowledge and understanding
        The coordination of the flow of goods and services …
        AO2 Application …
    → the AO1 knowledge line is the definition (the AO2 part is about the
      case, so it is left out).

The same term is often asked in several papers. Entries are MERGED by term,
and every paper it came from is kept, so a student can see "asked in
May/June 2024 Paper 1 and Oct/Nov 2025 Paper 1".

This is the same OKF idea as the rest of the app: every definition carries
its board and grade, so a grade-13 student sees grade-12 terms too, but a
grade-12 student never sees grade-13 ones. Adding a new mark scheme adds its
terms automatically (refresh the library on the Add content page).

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    knowledge_framework.build_catalogue()  ──► every mark scheme document
            │
    chunker.list_questions(doc)            ──► one Chunk per question
            │
            ▼
    glossary.py (you are here)
        _term_of(question)        "Define the term X." → "X"
        _definition_of(chunk)     the full-mark definition text
        build_glossary(catalogue) ──► List[Term], merged and sorted A→Z
            │
            ▼
    views/vocabulary.py  shows the glossary, the flashcards and the quiz;
    database.py          remembers which terms each student knows
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from chunker import list_questions
from grade_keywords import topic_of
from knowledge_framework import Catalogue


@dataclass
class Term:
    """One glossary entry."""
    key: str                       # normalised name, used as an ID: "opportunity cost"
    term: str                      # as shown: "Opportunity cost"
    definition: str                # the full-mark definition from the mark scheme
    partial: str                   # what only earns PARTIAL credit (a common mistake)
    board: str                     # e.g. "CIE"
    grade: int                     # the EARLIEST grade it appears in
    topic: Optional[str]           # e.g. "Marketing" (from grade_keywords), or None
    sources: List[str] = field(default_factory=list)   # "9609 May/June 2024 Paper 1 (variant 2) · 1(a)"

    @property
    def letter(self) -> str:
        """The A–Z heading this term sits under ("#" for terms starting with a digit)."""
        first = self.term[:1].upper()
        return first if first.isalpha() else "#"


# ---------------------------------------------------------------------------
# 1. "Define the term X." → "X"
# ---------------------------------------------------------------------------
_ASKS = re.compile(r"^(?:define|explain)\s+the\s+term\s*(.+)$", re.IGNORECASE)


def _clean(text: str) -> str:
    """Remove PDF markdown (bold **, italics _), '<br>' breaks and extra spaces."""
    text = text.replace("<br>", " ")
    text = re.sub(r"[*_]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .:;,‘’'\"")


def _term_of(question_line: str) -> Optional[str]:
    match = _ASKS.match(_clean(question_line))
    if not match:
        return None
    term = _clean(match.group(1))
    term = re.sub(r"\s*\[\d+\]$", "", term)           # a trailing "[2]" mark
    term = re.sub(r"\s*\((?:line|lines|paragraph)\s*[\d\s,–-]+\)", "", term, flags=re.IGNORECASE)  # "(line 16)"
    if not term or len(term.split()) > 6:
        return None
    return term[0].upper() + term[1:]


# ---------------------------------------------------------------------------
# 2. The definition itself
# ---------------------------------------------------------------------------
# THEORY: the PDF→Markdown conversion breaks the mark scheme's bullet points
# over several lines and mixes in marking instructions. So we:
#   1. cut out the AO1 "indicative content" block (the model answers);
#   2. rebuild the bullet points (a line without a bullet continues the one before);
#   3. drop marking instructions ("May include", "(max 1 mark)", "No further marks…");
#   4. split full-credit bullets from partial-credit ones;
#   5. keep the first full-credit bullet as THE definition (short fragments
#      such as "Dividing a market" are joined with the next ones).
_END = re.compile(r"^(ao2 application|ao3 analysis|ao4 evaluation|accept all valid|mark grid)", re.IGNORECASE)
_NOISE = re.compile(r"^(may include|will include|responses may include|indicative content|knowledge of the term|"
                    r"no creditable|no further marks|the following definitions are examples|a clear definition that|"
                    r"clear understanding of the term|\d+ marks? for|or|and|allow\b|do not accept|"
                    r"knowledge of [\w\s()/-]+ (?:will include|including)|aim of|ao1 knowledge)", re.IGNORECASE)
_LEAD = re.compile(r"^(?:knowledge of [^.;:]*?(?:may include|will include|including)|may include|will include|"
                   r"clear understanding\s*\(?\d?\s*(?:marks?)?\)?|responses may include)\s*[,;:.-]?\s*",
                   re.IGNORECASE)
_TAIL = re.compile(r"\s[–-]\s*reference must|\.\s+(?:accept|allow|do not|note|award|this)\b|"
                   r"\s(?:put \d|note\s?:|no further marks|clear understanding of the term|\(clear definition|"
                   r"clear understanding|partial understanding|\[\d\]|or$)", re.IGNORECASE)
_NOTE = re.compile(r"is worth \d marks?|^(?:clear understanding )?of the term\b|^award (?:one|two|\d) marks?|"
                   r"^must (?:be|show|include)|^knowledge of an? [\w\s]+businesses|^identification of part|"
                   r"^this is indicated|^the following|\btick", re.IGNORECASE)
_GLUED = [(re.compile(r"(benefits)(forgone)"), r"\1 \2"), (re.compile(r"(lost)(of)\b"), r"\1 \2"),
          (re.compile(r"\b(the|a)(processes|decision)\b"), r"\1 \2"), (re.compile(r"\b(when a)(decision)"), r"\1 \2")]
_MARK_NOTES = re.compile(r"\((?:max\s*)?\d\s*marks?\)|\(\d\)|\((?:clear|partial) definition\)|"
                         r"(?:clear|partial) understanding\s*\(\d marks?\)\.?|\bmax \d marks?\b|\s\d\s*$",
                         re.IGNORECASE)


def _items(block: List[str]) -> List[Tuple[str, bool]]:
    """Rebuild bullet points: [(text, is_partial_credit), …]."""
    items: List[List] = []          # [text, partial?]
    partial = False
    new_item = True
    for raw in block:
        line = raw.strip()
        if re.match(r"^partial understanding", line, re.IGNORECASE):
            partial, new_item = True, True
            continue
        if re.match(r"^clear understanding\s*(\(\d marks?\))?\s*$", line, re.IGNORECASE):
            partial, new_item = False, True
            continue
        bullet = bool(re.match(r"^[•–\-]\s*", line))
        line = re.sub(r"^[•–\-]\s*", "", line)
        if not line:                       # a lone "•": the next line starts a new bullet
            new_item = True
            continue
        previous = items[-1][0].rstrip() if items else ""
        # A wrapped line continues its bullet: it starts in lower case, or the
        # previous line clearly stopped mid-phrase ("… and", "… /", "… of").
        continues = bool(previous) and not previous.endswith((".", ":")) and (
            line[:1].islower() or line[:1] in "/(" or
            re.search(r"(/|,|\b(and|or|of|the|a|an|to|in|by|for|with|that|which))$", previous))
        if bullet or new_item or not items or not continues:
            items.append([line, partial or bool(re.search(r"\(partial definition\)|partial understanding",
                                                           line, re.IGNORECASE))])
        else:
            items[-1][0] += " " + line     # a wrapped line: continue the same bullet
        new_item = False
        if re.search(r"partial understanding", line, re.IGNORECASE):
            partial = True
    cleaned = []
    for text, is_partial in items:
        text = _MARK_NOTES.sub("", text).replace("…", " ").replace("_", " ")
        if _NOTE.search(text):                         # a note to examiners, not a definition
            continue
        text = re.sub(r"\s*\((?:accept|allow|must|but)\b[^)]*\)", "", text, flags=re.IGNORECASE)
        text = _LEAD.sub("", text)                     # "Knowledge of X may include: …" → "…"
        text = _TAIL.split(text)[0]                    # cut examiner notes at the end
        for pattern, fix in _GLUED:                    # words the PDF glued together
            text = pattern.sub(fix, text)
        text = re.sub(r"\s+", " ", text).strip(" ;:,.")
        text = re.sub(r"\s+(or|and)$", "", text)
        text = re.sub(r"[;\s]+\d\s*$", "", text).strip(" ;:,.")   # a stray mark number ("…market; 2")
        if text and not _NOISE.match(text) and len(text.split()) >= 2:
            cleaned.append((text, is_partial))
    return cleaned


def _sentence(parts: List[str]) -> str:
    parts = [p.strip(" ;.") for p in parts if re.search(r"[A-Za-z]{2,}", p)]   # drop stray "2" marks
    text = "; ".join(parts)
    return (text[0].upper() + text[1:] + ".") if text else ""


def _definition_of(text: str) -> Tuple[str, str]:
    """(full-mark definition, partial-credit answer) from one question's mark-scheme text."""
    body = text.split("MARK GRID FOR THIS QUESTION", 1)[0]
    lines = [_clean(l) if not _clean(l).startswith(("•", "–")) else _clean(l) for l in body.splitlines()]
    lines = [l for l in lines if l]
    # The AO1 model answers start after "Indicative content", under a heading
    # that is EXACTLY "AO1 Knowledge and understanding" (the grid's header
    # "AO1 Knowledge and understanding AO2 Application" is not it).
    indicative = [i for i, l in enumerate(lines) if re.match(r"(indicative content|responses may include)", l,
                                                             re.IGNORECASE)]
    heads = [i for i, l in enumerate(lines) if re.fullmatch(r"ao1 knowledge and understanding( marks)?", l,
                                                            re.IGNORECASE)]
    after = [i for i in heads if not indicative or i > indicative[0]]
    # Try the most likely heading first; if it gives no real definition (e.g.
    # it was the marking grid's own "AO1 Knowledge… / 1 mark" header), try the next.
    starts = [h + 1 for h in after] + [h + 1 for h in reversed(heads) if h not in after]
    if indicative:
        starts.append(indicative[-1] + 1)
    for begin in starts:
        block = []
        for l in lines[begin:]:
            if _END.match(l):
                break
            block.append(l)
        items = _items(block)
        full = [t for t, partial in items if not partial]
        part = [t for t, partial in items if partial]
        if not full:
            continue
        chosen = [full[0]]
        for extra in full[1:4]:             # fragments like "Dividing a market" → add the next bullets
            if len(" ".join(chosen).split()) >= 8:
                break
            chosen.append(extra)
        definition = _sentence(chosen)
        if len(definition.split()) >= 5:
            return definition, _sentence(part[:2])
    return "", ""


# ---------------------------------------------------------------------------
# 3. Building the whole glossary
# ---------------------------------------------------------------------------
def _key(term: str) -> str:
    """The ID used to MERGE the same term from different papers:
    "Direct costs" = "Direct cost", "Quaternary sector of the economy" = "Quaternary sector",
    "Corporate social responsibility (CSR)" = "Corporate social responsibility"."""
    key = re.sub(r"\([^)]*\)", " ", term.lower())
    key = re.sub(r"\bof the economy\b", " ", key)
    words = re.sub(r"[^a-z0-9]+", " ", key).split()
    if words and len(words[-1]) > 4 and words[-1].endswith("s") and not words[-1].endswith("ss"):
        words[-1] = words[-1][:-1]
    return " ".join(words)


def build_glossary(catalogue: Catalogue) -> List[Term]:
    """Every defined term in every converted mark scheme, merged and sorted A→Z."""
    merged: Dict[Tuple[str, str], Term] = {}
    for doc in catalogue.documents:
        if doc.doc_type != "mark_schemes" or not doc.markdown_path:
            continue
        for chunk in list_questions(doc):
            first = chunk.text.splitlines()[0] if chunk.text else ""
            term = _term_of(first)
            if not term:
                continue
            definition, partial = _definition_of(chunk.text)
            if len(definition.split()) < 5:      # nothing usable (or only a list of fragments)
                continue
            source = f"{doc.title.replace(' — Mark scheme', '')} · Q{chunk.question}"
            entry = merged.get((doc.board, _key(term)))
            if entry is None:
                merged[(doc.board, _key(term))] = Term(
                    key=_key(term), term=term, definition=definition, partial=partial, board=doc.board,
                    grade=doc.grade, topic=topic_of(doc.board, f"{term} {definition}"), sources=[source])
                continue
            # Seen before in another paper: keep the earliest grade, add the
            # source, and prefer the most complete (longest) definition.
            entry.grade = min(entry.grade, doc.grade)
            if source not in entry.sources:
                entry.sources.append(source)
            if len(definition) > len(entry.definition):
                entry.definition = definition
            if len(partial) > len(entry.partial):
                entry.partial = partial
    return sorted(merged.values(), key=lambda t: t.term.lower())


def terms_for(glossary: List[Term], board: str, grade: int) -> List[Term]:
    """The OKF rule: this board, this grade AND earlier grades."""
    return [t for t in glossary if t.board == board and t.grade <= grade]
