"""
chunker.py — STEP 2: cutting documents into searchable pieces ("chunks").
=========================================================================

THEORY (for beginners)
----------------------
A mark scheme is 15–25 pages long but a student answers ONE question. If we
gave the AI whole documents, the useful part would be buried. So RAG systems
split documents into small pieces called CHUNKS and later fetch only the few
chunks that matter.

How we cut matters a lot. Cutting every 1,000 characters would slice a
question's marking guidance in half. Instead we cut along the document's own
structure — exam mark schemes are tables whose rows start with the question
number:

    |1(a)|Define the term 'buffer inventory'. … Indicative content …|2|
    |1(b)|Explain one advantage … AO1 … AO2 …|3|

So each chunk = everything the mark scheme says about ONE question
("1(a)", "3(c)", "1(b)(ii)"…). Text that is not about one question (general
marking principles, "level" grids used by several questions) goes into one
GENERAL chunk per document, which we attach whenever any of that document's
questions is used.

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    knowledge_framework.py  gives a Document (with labels and its text)
            │
            ▼
    chunker.py (you are here)
        chunk_document(doc) ─► chunk_mark_scheme()      for mark schemes
                              ─► chunk_examiner_report()  for examiner reports
            │  returns a list of Chunk objects
            ▼
    retriever.py  indexes the chunks and searches them
    app.py        uses list_questions() to fill the "which question?" menu
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

from config import MAX_GENERAL_GUIDANCE_CHARS
from knowledge_framework import Document


# ---------------------------------------------------------------------------
# 1. THE CHUNK RECORD
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Chunk:
    document: Document         # which document it came from (keeps the OKF labels)
    kind: str                  # "question" | "general" | "report"
    question: Optional[str]    # normalised question number, e.g. "1(b)(ii)"
    text: str                  # the readable text of the chunk
    # For mark-scheme questions only (read from the mark scheme by
    # chunk_mark_scheme(); empty when the mark scheme doesn't say):
    marks: Optional[int] = None                 # total marks, e.g. 12
    ao_marks: Tuple[Tuple[str, int], ...] = ()  # e.g. (("AO1", 2), ("AO2", 2), ("AO3", 2), ("AO4", 6))

    @property
    def chunk_id(self) -> str:
        """A unique, readable ID — shown to the student as a source reference."""
        part = self.question or self.kind
        return f"{self.document.board}/{self.document.stem}#{part}"

    @property
    def question_preview(self) -> str:
        """The first line of a question chunk = the question itself (mark schemes
        repeat the question before the answers). Used in the question menu."""
        first = self.text.strip().splitlines()[0] if self.text.strip() else ""
        return first[:160]


# ---------------------------------------------------------------------------
# 2. QUESTION NUMBERS — one standard spelling for every way people type them
# ---------------------------------------------------------------------------
_ROMAN = re.compile(r"^(i{1,3}|iv|v|vi{0,3}|ix|x)$")


def normalise_question_id(raw: str) -> Optional[str]:
    """Turn 'Q1a', '1 (a)', '1(a)(ii)', '1aii' into one standard form: '1(a)(ii)'.

    Used twice: on mark-scheme rows (so chunks get clean IDs) and on what the
    student types (so the two can be compared). Same function both sides =
    they always match.
    """
    if not raw:
        return None
    text = raw.lower().replace("question", "").replace("q", "").replace(" ", "")
    match = re.match(r"^(\d{1,2})(.*)$", text)
    if not match:
        return None
    number, rest = match.groups()
    parts = re.findall(r"[a-z]+", rest)
    # "1aii" has no brackets, so "aii" arrives as one part: split it into "a"+"ii".
    if len(parts) == 1 and len(parts[0]) > 1 and _ROMAN.match(parts[0][1:]) and not _ROMAN.match(parts[0]):
        parts = [parts[0][0], parts[0][1:]]
    return number + "".join(f"({p})" for p in parts)


def question_sort_key(question_id: str):
    """Sort '2(a)' before '10(a)' (numbers as numbers, not as text)."""
    match = re.match(r"(\d+)(.*)", question_id or "")
    return (int(match.group(1)), match.group(2)) if match else (999, question_id or "")


# ---------------------------------------------------------------------------
# 3. MARK SCHEMES — split table rows by question number
# ---------------------------------------------------------------------------
# A question row starts with |<question id>| written WITHOUT bold.
# (The "level" grids use bold numbers like |**2 **| — those are NOT questions,
# so the pattern deliberately refuses a "*" straight after the first "|".)
# Some PDFs leave a stray line break in the cell ("|2(b)<br>|"), so "<br>" is
# allowed after the number.
_QUESTION_ROW = re.compile(r"^\|\s*(\d{1,2}(?:\s*\([a-z]{1,4}\))*)\s*(?:<br>\s*)*\|(?!\|)")

# Rows of a MARK GRID also start with a plain number (the marks), e.g.
# "|3|Correct answer…", "|2|**Both** of the following", "|0|No creditable…".
# Their next cell starts with wording like this, which no real question does.
_MARK_GRID_CELL = re.compile(
    r"^[\s*_]*(\d+\s*(?:[–-]\s*\d+\s*)?marks?\b|no creditable|correct answer|(?:both|one)\b[\s*_]*of the following)",
    re.IGNORECASE,
)


def _question_row_kind(qid: str, next_cell: str, last_question: Optional[str], has_parts: set) -> str:
    """Decide what a row that starts with a number really is:

    "new"          → the start of a (new) question, e.g. |1(b)|Explain one…
    "continuation" → more text for the LAST question: page breaks sometimes
                     repeat only the main number, e.g. |5|… while inside 5(a)
    "other"        → not a question: a mark-grid row or a calculation table row

    has_parts = question numbers that have parts in this document, e.g. {"1", "5"}
    when 1(a) and 5(a) exist. A number with parts never also stands alone, so a
    bare |5| row can only be a continuation or a mark-grid row.
    """
    if not re.search(r"[A-Za-z]{3,}", next_cell):
        return "other"          # |3|4.0|0.658|… = year 3 of a cash-flow table
    if qid == "0" or _MARK_GRID_CELL.match(next_cell):
        return "other"          # no exam has a question 0; mark grids list marks
    if qid in has_parts:
        if last_question and last_question.startswith(qid + "("):
            return "continuation"
        return "other"          # e.g. |2|Formula… inside question 1(b)(i)
    return "new"


# PDF-to-text conversion sometimes loses the space between words in bold
# question text: "Define the termoutsourcing", "Explainone advantage". These
# patterns put the space back, so search matches and previews read properly.
_GLUED_WORDS = [
    # [*_]* skips Markdown bold/italic markers: "the term**intrapreneur**"
    (re.compile(r"\b(the term)(?=[*_]*[a-z‘'][a-z]{2,})"), r"\1 "),
    (re.compile(r"\b(Explain|Analyse|Evaluate|Identify|Define|Discuss|Calculate)"
                r"(?=[*_]*(?:one|two|the|whether|why|how)\b)"), r"\1 "),
]


def _repair_text(text: str) -> str:
    for pattern, replacement in _GLUED_WORDS:
        text = pattern.sub(replacement, text)
    return text


# The label put in front of a mark grid attached to a question chunk.
# retriever.py uses it to leave grids out of the search index.
GRID_HEADING = "MARK GRID FOR THIS QUESTION (level descriptors):"
_USED_FOR = re.compile(r"used for\s+(.*)", re.IGNORECASE)
# Text that marks a block as a MARK GRID: bold level rows (|**2 **|), the word
# "Level", or mark bands like "3–4 marks" / "**2 marks**".
_GRID_SIGNATURE = re.compile(r"\|\s*\*\*\s*\d\s*\*\*\s*\||\bLevel\b|\d\s*[–-]\s*\d\s*marks|\*\*\d\s*marks?\*\*",
                             re.IGNORECASE)


def _grid_text(lines: List[str]) -> str:
    """Tidy a grid for the AI: keep table rows (as 'cell | cell'), drop page
    furniture such as page breaks, |---| separators and repeated headers."""
    kept = []
    for line in lines:
        stripped = line.strip()
        if (not stripped or stripped.startswith("-----") or re.match(r"^\|[\s\-|:]+\|?$", stripped)
                or "**Question** **Answer**" in stripped or _USED_FOR.search(stripped)):
            continue
        if stripped.startswith("|"):
            cells = [c.strip() for c in _repair_text(stripped).replace("<br>", " ").strip("|").split("|")]
            stripped = " | ".join(c for c in cells if c and not re.match(r"^Col\d+$", c))
        kept.append(stripped)
    return "\n".join(kept)


# ---------------------------------------------------------------------------
# MARKS PER ASSESSMENT OBJECTIVE — read from the mark scheme, never guessed
# ---------------------------------------------------------------------------
# THEORY: examiners split a question's marks between the four skills, e.g. a
# 12-mark "Evaluate" question = AO1 2 + AO2 2 + AO3 2 + AO4 6. The AI must not
# invent that split, so we read it from the mark scheme here, store it on the
# Chunk, and marker.py forces the AI's per-skill marks to fit it.
# Cambridge mark schemes state the split in one of these ways (tried in order;
# a split is only accepted if it adds up to the question's total):
#   1. a mark-grid header:  "Level | AO1 Knowledge… 2 marks | AO2 Application 2 marks | …"
#   2. a header with the marks on the next line: "AO1 Knowledge… AO2 Application" / "1 mark 2 marks"
#   3. a sentence: "THERE ARE 3 MARKS … 1 mark for knowledge and understanding and 2 marks for application"
#   4. inline notes: "AO1 Knowledge and understanding – 1 mark", "AO3 Analysis – up to 2 marks"
#      (for "two advantages" questions these are per advantage, so ×2)
#   5. only ONE skill named at all (e.g. a "Define" question) → it gets every mark
_MARKS_CELL = re.compile(r"\|\s*\**\s*(\d{1,2})\s*\**\s*\|?\s*$")
# The splits every 9609 mark scheme that DOES state them uses (see rule 6).
_STANDARD_SPLITS = {
    5: (("AO1", 1), ("AO2", 2), ("AO3", 2)),                 # "Analyse one …"
    8: (("AO1", 2), ("AO2", 2), ("AO3", 4)),                 # "Analyse two …"
    12: (("AO1", 2), ("AO2", 2), ("AO3", 2), ("AO4", 6)),    # "Evaluate …"
}
_SKILL_WORDS = {"knowledge": "AO1", "application": "AO2", "analysis": "AO3", "evaluation": "AO4"}


def _accept(found: Dict[str, int], total: Optional[int]) -> Optional[Tuple[Tuple[str, int], ...]]:
    """Return the split, sorted AO1→AO4, if it adds up to the total."""
    if found and total and sum(found.values()) == total:
        return tuple(sorted(found.items()))
    return None


def ao_allocation(text: str, total: Optional[int]) -> Tuple[Optional[int], Tuple[Tuple[str, int], ...]]:
    """Return (total marks, split per AO) for one mark-scheme question.

    If the Marks column was unreadable (total is None), a split read from an
    explicit AO header (ways 1–2) also gives us the total: it is their sum.
    """
    lines = [re.sub(r"[*_]", "", l).strip() for l in text.replace("<br>", "\n").splitlines()]
    lines = [l for l in lines if l]
    flat = " ".join(lines)
    header_splits = []
    # 1. A header line naming two or more AOs, each with its marks.
    for line in lines:
        if len(set(re.findall(r"AO[1-4]", line))) >= 2:
            pairs = re.findall(r"AO([1-4])[^|\d]*?(\d+)\s*marks?", line)
            header_splits.append({f"AO{a}": int(m) for a, m in pairs})
    # 2. AO names on one line, their marks on the next ("1 mark 2 marks").
    for i, line in enumerate(lines[:-1]):
        codes = re.findall(r"AO([1-4])", line)
        numbers = re.findall(r"(\d+)\s*marks?", lines[i + 1])
        if len(codes) >= 2 and len(numbers) >= len(codes):
            header_splits.append({f"AO{a}": int(m) for a, m in zip(codes, numbers)})
    # 2b. One AO per line, its marks on the same or one of the next 3 lines:
    #     "AO1 Knowledge and" / "understanding" / "2 marks" / "AO2 Application" / "2 marks"
    found: Dict[str, int] = {}
    for i, line in enumerate(lines):
        code = re.match(r"AO([1-4])\b", line)
        if code and f"AO{code.group(1)}" not in found:
            for nxt in lines[i:i + 4]:
                if nxt is not line and re.match(r"AO[1-4]", nxt):
                    break
                m = re.search(r"(\d+)\s*marks?\b", nxt)
                if m:
                    found[f"AO{code.group(1)}"] = int(m.group(1))
                    break
    if len(found) >= 2:
        header_splits.append(found)
    for split in header_splits:
        if split and (total is None or sum(split.values()) == total):
            return sum(split.values()), tuple(sorted(split.items()))
    first = lines[0].lower() if lines else ""
    if not total and "calculat" in " ".join(lines[:2]).lower():
        # Calculation questions whose Marks cell was unreadable: the top band
        # in "Exemplars and annotations" ("3 marks Correct answer") is the total.
        bands = [int(m) for m in re.findall(r"\b(\d{1,2})\s*marks?\b", flat)]
        total = max(bands) if bands else None
    if not total:
        return total, ()
    # 3a. Command words that test ONE skill. Cambridge's syllabus defines
    #     "Identify / Define / State / Give" as knowledge (AO1) and
    #     "Calculate" as applying a method to the case data (AO2). These mark
    #     schemes don't always label them, so the command word decides.
    #     (lstrip of punctuation, and no \b at the end: PDF text sometimes
    #     glues words together, e.g. "Identifyonebarrier".)
    if re.match(r"\W*(identify|define|state|give)", first):
        return total, (("AO1", total),)
    if "calculat" in " ".join(lines[:2]).lower():
        return total, (("AO2", total),)
    # 3. "1 mark for knowledge and understanding and 2 marks for application".
    found = {_SKILL_WORDS[w.lower()]: int(m)
             for m, w in re.findall(r"(\d+)\s*marks?\s+for\s+(knowledge|application|analysis|evaluation)", flat, re.I)}
    split = _accept(found, total)
    if split:
        return total, split
    # 4. Inline notes, with or without "AOn": "Application – 2 marks for …",
    #    "AO3 Analysis – up to 2 marks" (first mention of each skill).
    found = {}
    for w, m in re.findall(r"(?:AO[1-4]\s*)?(Knowledge|Application|Analysis|Evaluation)[A-Za-z ]*?\s[–-]\s*"
                           r"(?:up to\s*)?(\d+)\s*marks?", flat, re.I):
        found.setdefault(_SKILL_WORDS[w.lower()], int(m))
    if found:
        per_point = sum(found.values())
        if total % per_point == 0:  # e.g. 4 marks per advantage × 2 advantages = 8
            split = _accept({k: v * (total // per_point) for k, v in found.items()}, total)
            if split:
                return total, split
    # 5. Only one skill mentioned anywhere → all the marks are for that skill.
    named = set(re.findall(r"AO([1-4])", flat))
    if len(named) == 1:
        return total, ((f"AO{named.pop()}", total),)
    # 6. The skills are named but their marks aren't. Every Cambridge 9609
    #    question of the same size and skills uses the same split (checked
    #    across all the mark schemes), so we use that standard split.
    standard = _STANDARD_SPLITS.get(total)
    if standard and {f"AO{a}" for a in named} == {code for code, _ in standard}:
        return total, standard
    return total, ()


def _clean_row(line: str) -> str:
    """Make a Markdown table row readable: '|1(a)|Define…<br>…|2|' → plain lines."""
    text = _repair_text(line).replace("<br>", "\n")
    text = re.sub(r"\|\s*Col\d+\s*", "|", text)   # remove "Col3" filler cells
    cells = [c.strip() for c in text.strip().strip("|").split("|")]
    return "\n".join(c for c in cells if c)


def chunk_mark_scheme(doc: Document) -> List[Chunk]:
    text = doc.read_text()
    lines = text.splitlines()

    # The first pages hold "General marking principles" in a numbered table
    # (|1|Examiners must…). Those rows look like question 1, 2, 3… so we only
    # start recognising question rows after the page break that ends them.
    start = 0
    for i, line in enumerate(lines):
        if "general marking principles" in line.lower():
            for j in range(i, len(lines)):
                if lines[j].strip().startswith("-----"):
                    start = j
                    break
            break

    questions: Dict[str, List[str]] = {}
    general: List[str] = lines[:start]
    current: Optional[str] = None        # the question whose table we are inside
    last_question: Optional[str] = None  # the most recent question (survives page breaks)

    # MARK GRIDS (level descriptors) are printed OUTSIDE the question tables,
    # in one of two ways. We find them and attach each grid to its question(s),
    # so a question chunk carries everything needed to mark it.
    #  • Labelled:   "Used for Q1(b), Q2(b) and Q3(b)" followed by the grid.
    #  • Unlabelled: the grid printed just before the question it belongs to.
    grids: Dict[str, str] = {}
    totals: Dict[str, int] = {}   # question → total marks (from the Marks column)
    between: List[str] = []       # non-question lines since the last question row
    label_targets: List[str] = []  # questions named by the latest "Used for …" line
    label_lines: List[str] = []

    def finish_label() -> None:
        if label_targets and _GRID_SIGNATURE.search("\n".join(label_lines)):
            for target in label_targets:
                grids[target] = _grid_text(label_lines)
        label_targets.clear()
        label_lines.clear()

    # First pass: which question numbers have parts, like "5" when 5(a) exists?
    has_parts = set()
    for line in lines[start:]:
        match = _QUESTION_ROW.match(line)
        if match and "(" in match.group(1):
            has_parts.add(re.match(r"\d+", match.group(1)).group())

    # Second pass: sort every line into a question or the general guidance.
    for line in lines[start:]:
        match = _QUESTION_ROW.match(line)
        kind = "other"
        if match:
            qid = normalise_question_id(match.group(1))
            kind = _question_row_kind(qid, line[match.end():].split("|")[0], last_question, has_parts)
        if kind in ("new", "continuation"):
            finish_label()
            if kind == "new":
                # An unlabelled grid just before a new question belongs to it.
                if _GRID_SIGNATURE.search("\n".join(between)) and qid not in grids \
                        and not any(_USED_FOR.search(b) for b in between):
                    grids[qid] = _grid_text(between)
                # A new question row: remember which question we are inside.
                current = last_question = qid
                questions.setdefault(current, []).append(_clean_row(line[match.end():]))
            else:
                current = last_question
                questions[current].append(_clean_row(line[match.end():]))
            # The LAST cell of a question row is the "Marks" column (|…|12|).
            marks_cell = _MARKS_CELL.search(line)
            if marks_cell and current not in totals:
                totals[current] = int(marks_cell.group(1))
            between = []
        elif line.startswith("|") and current:
            # Another row of the SAME table (e.g. "|3 marks|Correct answer|…").
            if not re.match(r"^\|[\s\-|:]+\|?$", line):  # skip |---|---| separators
                questions[current].append(_clean_row(line))
        else:
            # Anything outside a question table is general guidance.
            if not line.startswith("|"):
                current = None
            general.append(line)
            between.append(line)
            label = _USED_FOR.search(line)
            if label:
                finish_label()
                label_targets.extend(normalise_question_id(q) for q in
                                     re.findall(r"\d{1,2}(?:\s*\([a-z]{1,4}\))*", label.group(1)))
            elif label_targets:
                label_lines.append(line)
    finish_label()

    chunks = []
    for qid, rows in questions.items():
        text = "\n".join(rows)
        if qid in grids:
            text += f"\n\n{GRID_HEADING}\n" + grids[qid]
        total, split = ao_allocation(text, totals.get(qid))
        chunks.append(Chunk(doc, "question", qid, text, total, split))
    general_text = "\n".join(general).strip()
    if general_text:
        chunks.append(Chunk(doc, "general", None, general_text[:MAX_GENERAL_GUIDANCE_CHARS]))
    return chunks


# ---------------------------------------------------------------------------
# 4. EXAMINER REPORTS — split by "Question …" headings, else by size
# ---------------------------------------------------------------------------
# The question number is the digits plus any parts that follow it:
#   "Question 1(a)(ii)"  "Question 3 (c)"  "Question 1a"
# A part must be in brackets, or be one letter (plus an optional roman
# numeral) stuck straight onto the number ("1a", "1aii") and ending there. Plain words after a space are NOT
# parts: the old pattern also accepted those, so "Question 4 required an
# analysis..." became the made-up question "4(required...)" and that advice
# was never matched to question 4. The (?![a-z]) stops "1and" counting as "1(and)".
_REPORT_QUESTION = re.compile(
    r"^\W*question\s+(\d{1,2}(?:[a-z](?:iv|ix|v?i{0,3})(?![a-z]))?(?:\s?\([a-z]{1,4}\))*)",
    re.IGNORECASE,
)


def chunk_examiner_report(doc: Document, max_chars: int = 2_000) -> List[Chunk]:
    """Examiner reports are prose ("Question 1(a) — most candidates…").
    We start a new chunk at each "Question X" line, and also whenever a chunk
    grows past max_chars, so no single chunk is too big to be useful."""
    chunks: List[Chunk] = []
    buffer: List[str] = []
    current: Optional[str] = None

    def flush():
        body = "\n".join(buffer).strip()
        if body:
            chunks.append(Chunk(doc, "report", current, body))
        buffer.clear()

    for line in doc.read_text().splitlines():
        match = _REPORT_QUESTION.match(line.strip())
        if match or sum(len(b) for b in buffer) > max_chars:
            flush()
            if match:
                current = normalise_question_id(match.group(1))
        buffer.append(line)
    flush()
    return chunks


# ---------------------------------------------------------------------------
# 5. THE ENTRY POINT used by retriever.py and app.py
# ---------------------------------------------------------------------------
# lru_cache remembers the result for each Document, so a 20-page mark scheme
# is only cut up once per app session (Documents are frozen, so they can be
# cache keys). Editing a file changes nothing until "Refresh library" in app.py
# clears this cache.
@lru_cache(maxsize=None)
def chunk_document(doc: Document) -> tuple:
    if not doc.is_readable:
        return ()
    if doc.doc_type == "mark_schemes":
        return tuple(chunk_mark_scheme(doc))
    if doc.doc_type == "examiner_reports":
        return tuple(chunk_examiner_report(doc))
    return ()


def list_questions(doc: Document) -> List[Chunk]:
    """Every question chunk of one mark scheme, in exam order (for the menu)."""
    found = [c for c in chunk_document(doc) if c.kind == "question"]
    return sorted(found, key=lambda c: question_sort_key(c.question))
