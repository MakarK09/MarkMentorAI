"""
strict_marking.py — STEP 4b: checking the AI's mark against the mark scheme's own rules.
=======================================================================================

THEORY (for beginners)
----------------------
A small local model (Qwen 4B) is a GENEROUS examiner: it tends to give the top
level whenever an answer "looks long and good". Real examiners are stricter:
they place an answer in a level only when EVERY requirement written in that
level's descriptor is visibly met. So instead of trusting the model's number,
we split marking into two jobs:

  1. The AI is the READER. It copies, word for word, the sentences of the
     student's answer that show each skill (AO1–AO4), and for evaluation it
     copies the student's final judgement, the reasons behind it and the
     counter-argument. It also suggests a level. (marker.py asks for this in
     the `level_audit` and `evaluation_audit` parts of the form.)
     Because a small model often quotes only fragments, this file ALSO reads
     the answer's structure itself (read_structure): where the conclusion
     is, which sentences argue the other side, which use the case, and how
     long each chain of reasoning is.

  2. This file is the RULE-KEEPER. It reads the requirements from the
     question's own MARK GRID (the level descriptors in the official mark
     scheme) and checks the AI's evidence against them:
        • every quote must really be in the student's answer (no invented credit);
        • a level that says "A developed judgement/conclusion is made" needs a
          real, supported final judgement;
        • a level that says "in context" needs evidence that names the case
          business or uses facts from the case study;
        • a level for "two points" needs two separate points;
        • "Developed analysis" needs a chain of at least two links
          (cause → impact → consequence), as the mark scheme says;
        • inside a band (e.g. 3–4 marks) the answer starts at the BOTTOM and
          only gets the top mark if it fully and securely meets the level.
     Then it turns the level into marks using the grid's own bands.

Nothing here is written for one particular question: every rule is triggered
by WORDS IN THE DESCRIPTOR of the question being marked. A grid that never
mentions "judgement" never needs one; a grid for "two points" needs two. Add a
new paper, and its own grid sets the rules.

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    chunker.py  puts each question's MARK GRID under GRID_HEADING in Chunk.text
            │
            ▼
    marker.mark_answer() → AI fills in MarkingReport (incl. level_audit)
            │
            ▼
    marker._strict_check()  calls  strict_marking.enforce(audit, chunk, question, answer, case, …)
            │        ├─ parse_grid(chunk)        bands per AO, from the grid text
            │        ├─ case_terms(...)          names / figures / facts of the case
            │        ├─ read_structure(answer)   conclusion, counter-argument, chains…
            │        ├─ verified(quote, answer)  is this quote really in the answer?
            │        └─ _place(...)              level + mark inside the band
            ▼
    returns {AO: (marks, reasons)}  → _tidy() writes the marks into the report,
                                      and views/results.py shows the reasons
                                      under "Why marks were deducted".
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

from chunker import GRID_HEADING


# ---------------------------------------------------------------------------
# 1. READING THE MARK GRID — "Level | AO1 … | AO2 …" table → bands per AO
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Band:
    """One cell of the mark grid: e.g. AO4, Level 2, 3–4 marks, 'Developed evaluation…'."""
    level: int
    low: int          # lowest mark in the band (3 in "3–4 marks")
    high: int         # highest mark in the band (4 in "3–4 marks")
    descriptor: str   # the requirement text, with the PDF's bold markers removed


_BAND = re.compile(r"^\s*(\d{1,2})\s*(?:[–-]\s*(\d{1,2}))?\s*marks?\b", re.IGNORECASE)
_LEVEL_ROW = re.compile(r"^\*\*\s*(\d)\s*\*\*")


def _plain(text: str) -> str:
    """Remove bold markers (**), strike-through (~~) and extra spaces."""
    text = re.sub(r"[*~]+", " ", text)
    text = re.sub(r"(\w)-\s+(\w)", r"\1\2", text)          # "conclusio n"/"judge- ment" PDF splits
    return re.sub(r"\s+", " ", text).strip()


@lru_cache(maxsize=2048)
def _parse_grid_text(grid: str, split: Tuple[Tuple[str, int], ...]) -> Dict[str, Tuple[Band, ...]]:
    # "_" = italics in some converted PDFs ("**_3 _**"): not part of the words.
    lines = [l.strip().replace("_", "") for l in grid.splitlines() if l.strip()]
    header = next((l for l in lines if l.lower().startswith("level |")), None)
    if header is None:
        return {}
    columns = [re.search(r"AO(\d)", cell) for cell in header.split(" | ")[1:]]
    if not columns or not all(columns):
        return {}
    aos = [f"AO{m.group(1)}" for m in columns]

    found: Dict[str, Dict[int, Band]] = {ao: {} for ao in aos}
    for line in lines:
        row = _LEVEL_ROW.match(line)
        if not row:
            continue
        level = int(row.group(1))
        cells = [c for c in line.split(" | ")[1:]]
        if not cells or len(cells) > len(aos):
            continue
        # A row with fewer cells than columns (e.g. "Level 3" only exists for
        # AO4) belongs to the RIGHT-HAND columns: the PDF leaves the left ones empty.
        for ao, cell in zip(aos[-len(cells):], cells):
            text = _plain(cell)
            band = _BAND.match(text)
            if not band:
                continue
            low = int(band.group(1))
            high = int(band.group(2) or low)
            if level and low:
                found[ao][level] = Band(level, low, high, text[band.end():].strip())

    # Check each AO's bands against the mark scheme's own AO split: the top
    # band must end exactly at that AO's marks. If not, the table was garbled
    # by the PDF conversion and we don't use it (the AI's mark stays as it is).
    wanted = dict(split)
    result: Dict[str, Tuple[Band, ...]] = {}
    for ao, levels in found.items():
        if not levels or ao not in wanted:
            continue
        bands = sorted(levels.values(), key=lambda b: b.level)
        # A page break sometimes swallows the lowest row ("Level 1"). Its band
        # is simply the marks below the next level, so we fill the gap.
        if bands[0].level > 1 and bands[0].low > 1:
            bands.insert(0, Band(bands[0].level - 1, 1, bands[0].low - 1, ""))
        ordered = all(a.high < b.low for a, b in zip(bands, bands[1:]))
        if ordered and bands[-1].high == wanted[ao] and bands[0].low == 1:
            result[ao] = tuple(bands)
    return result


def parse_grid(chunk) -> Dict[str, Tuple[Band, ...]]:
    """Bands for every AO this question's grid describes, e.g.
    {"AO4": (Band(1, 1, 2, "Limited evaluation …"), Band(2, 3, 4, …), Band(3, 5, 6, …))}.
    Empty when the question has no usable grid (point-marked questions)."""
    if chunk is None or GRID_HEADING not in chunk.text or not chunk.ao_marks:
        return {}
    return _parse_grid_text(chunk.text.split(GRID_HEADING, 1)[1], tuple(chunk.ao_marks))


# ---------------------------------------------------------------------------
# 2. WHAT EACH DESCRIPTOR DEMANDS — read from its words, never hard-coded
# ---------------------------------------------------------------------------
def needs_judgement(descriptor: str) -> bool:
    """'A developed judgement/conclusion is made' → the answer must reach a
    supported, final judgement. ('A judgement … with limited supporting comment'
    OR 'an attempt to balance' — Level 1 — can be met without one.)"""
    return bool(re.search(r"developed\s+judge", descriptor, re.IGNORECASE))


def needs_context(descriptor: str) -> bool:
    """'… in the business context' / '… to a business context'."""
    return "context" in descriptor.lower()


def needs_balance(descriptor: str) -> bool:
    """'… which balance some key arguments' / 'an attempt is made to balance'."""
    return "balance" in descriptor.lower()


def counts_points(descriptor: str) -> bool:
    """A band that separates 'two points' (top of band) from 'one point' (bottom)."""
    d = descriptor.lower()
    return bool(re.search(r"\btwo\b", d) and re.search(r"\bone\b", d))


def is_developed(descriptor: str) -> bool:
    return descriptor.lower().lstrip(" •").startswith("developed") or " developed " in f" {descriptor.lower()} "


# ---------------------------------------------------------------------------
# 3. IS THIS QUOTE REALLY IN THE ANSWER?
# ---------------------------------------------------------------------------
# THEORY: models sometimes "remember" a point the student never wrote (or
# improve it while quoting). We compare word TRIGRAMS (runs of three words):
# a genuine quote shares most of its trigrams with the answer even if a word
# or two was changed, while an invented point shares almost none.
def _words(text: str) -> List[str]:
    return re.sub(r"[^a-z0-9$%£]+", " ", text.lower()).split()


def _trigrams(words: List[str]) -> set:
    return {tuple(words[i:i + 3]) for i in range(len(words) - 2)}


def verified(quote: str, answer: str, threshold: float = 0.6) -> bool:
    words = _words(quote)
    if not words:
        return False
    answer_words = _words(answer)
    if len(words) < 3:
        return " ".join(words) in " ".join(answer_words)
    grams = _trigrams(words)
    return len(grams & _trigrams(answer_words)) / len(grams) >= threshold


def position(quote: str, answer: str) -> float:
    """Where a quote sits in the answer: 0.0 = the start, 1.0 = the very end.
    Looks for the place where the WHOLE quote fits best (not just its first
    words, which may repeat the question and appear in the introduction too);
    when two places fit equally well, the later one is used."""
    words, answer_words = _words(quote), _words(answer)
    if len(words) < 3 or len(answer_words) < 3:
        return 0.0
    grams = _trigrams(words)
    best_i, best_hits = 0, -1
    for i in range(len(answer_words) - 2):
        hits = len(grams & _trigrams(answer_words[i:i + len(words)]))
        if hits >= best_hits:
            best_i, best_hits = i, hits
    return best_i / max(len(answer_words) - 1, 1)


# ---------------------------------------------------------------------------
# 4. CONTEXT, CHAINS OF ANALYSIS AND CONCLUSIONS — small, readable tests
# ---------------------------------------------------------------------------
_COMMON = set("""about above after again against because before being below between business businesses
could during every first further having large market markets other products product their there these
those through under until where which while would should customer customers increase increased
increasing company companies profit profits costs sales level levels price prices other""".split())


def case_terms(question: str, chunk, case_text: str) -> set:
    """Words that show an answer is about THIS business, taken from:
       • the business's name in the question ("FF" in "… objective for FF");
       • names and figures in the case study (people, $40 000, 2024 …);
       • the mark scheme's own AO2 Application list for the question
         ("Labour-intensive", "Limited production capacity", "weather" …)."""
    # The business/people the QUESTION names: "FF", "RCR", "Frank", "Tomas"…
    names = {w.lower() for w in re.findall(r"\b[A-Z][A-Za-z]*[A-Z]\b|\b[A-Z]{2,}\b", question)}
    names |= {w.lower() for w in re.findall(r"(?<=[a-z,] )([A-Z][a-z]{1,})\b", question)}
    names -= {"ao1", "ao2", "ao3", "ao4", "hrm", "ict", "uk", "usa", "eu"}
    # No business named ("… benefits to a business of …"): then "context" means
    # a well-chosen EXAMPLE of a business, not facts from a case study.
    specific = bool(names)
    case = case_text or ""
    # Proper nouns of the case (people, places, brands): capitalised in the
    # middle of a sentence and NEVER written in lower case anywhere in the case.
    # Only PROSE lines count: tables, headings (mostly capitalised words) and
    # the exam board's copyright notice are skipped.
    def is_prose(line: str) -> bool:
        words = re.findall(r"[A-Za-z]+", line)
        capitals = sum(w[0].isupper() for w in words)
        return (len(words) >= 6 and capitals / len(words) < 0.4 and not line.lstrip().startswith("|")
                and not re.search(r"cambridge|copyright", line, re.IGNORECASE))
    prose = "\n".join(l for l in case.splitlines() if is_prose(l))
    lower_words = set(re.findall(r"\b[a-z]{3,}\b", case))
    for name in set(re.findall(r"(?<=[a-z,] )([A-Z][a-z]{2,})\b", prose)):
        if name.lower() not in lower_words:
            names.add(name.lower())
    # Figures from the case: money, percentages and years ("$40 000", "15%", "2024").
    names |= {re.sub(r"[\s,]", "", m) for m in re.findall(r"[$£]\s?[1-9][\d,]*(?:\.\d+)?", case)}
    names |= set(re.findall(r"\b\d+(?:\.\d+)?%", case)) | set(re.findall(r"\b(?:19|20)\d{2}\b", case))
    # The mark scheme's own list of case facts for application (the indicative
    # AO2 section, i.e. the LONGEST "AO2 Application …" passage, not the grid header).
    text = chunk.text if chunk is not None else ""
    sections = re.findall(r"AO2 Application(.*?)(?=AO3 Analysis|AO4 Evaluation|$)", text, re.DOTALL)
    ao2 = max(sections, key=len) if sections else ""
    facts = {w for w in _words(ao2) if len(w) >= 5 and w not in _COMMON}
    facts -= {"application", "applies", "knowledge", "developed", "limited", "relevant", "context",
              "business", "twice", "methods", "growth", "point", "points", "marks", "chosen"}
    names -= {"ao1", "ao2", "ao3", "ao4", "the", "this", "level", "cie", "uk", "table", "figure", "appendix"}
    return {"names": names, "facts": facts, "specific": specific}


# Signs that a general question was applied to an example business.
_EXAMPLE = re.compile(r"\b(for example|for instance|e\.g\.|such as)\b|\b(?:a|an|the)\s+(?:\w+\s+)?(?:supermarket|retailer|"
                      r"manufacturer|restaurant|hotel|airline|bank|factory|shop|caf[eé]|bakery|hospital|school|"
                      r"farm|car maker|start-up|sole trader|partnership|charity|plc|ltd|multinational)\b", re.IGNORECASE)
_BRAND = re.compile(r"(?<=[a-z,] )[A-Z][a-z]+")   # a named company mid-sentence ("… such as Tesco …")


def in_context(quote: str, terms: dict) -> bool:
    """In context = names the business / a person / a figure from the case, or
    uses at least TWO of the case facts the mark scheme lists for application.
    (One shared word such as "organic" is not enough: it fits any business.)"""
    words = set(_words(quote))
    compact = re.sub(r"[\s,]", "", quote.lower())
    if not terms.get("specific", True) and (_EXAMPLE.search(quote) or _BRAND.search(quote)):
        return True
    if words & terms["names"] or any(t in compact for t in terms["names"] if not t.isalpha()):
        return True
    return len(words & terms["facts"]) >= 2


_LINKS = re.compile(r"\b(so|therefore|thus|hence|which|this means|this would|this could|this will|leads? to|"
                    r"leading to|resulting|results? in|as a result|because|meaning|causing|allowing|"
                    r"so that|in turn|consequently)\b", re.IGNORECASE)


def chain_links(quote: str) -> int:
    """How many links of reasoning a passage shows ("… so … which means …")."""
    return len(_LINKS.findall(quote))


_CONCLUDES = re.compile(r"\b(overall|in conclusion|to conclude|to summari[sz]e|on balance|ultimately|"
                        r"i (?:think|believe|recommend|would recommend))\b", re.IGNORECASE)
_REASON = re.compile(r"\b(because|this is because|depends?|depending|if|unless|as long as|provided|only if|since|"
                     r"due to|as this|as they|as it)\b", re.IGNORECASE)
_CONTRAST = re.compile(r"^\W*(however|on the other hand|but|although|though|despite|nevertheless|conversely|"
                       r"in contrast|alternatively|whereas)\b|\b(might not|may not|would not|could not) be\b",
                       re.IGNORECASE)


# ---------------------------------------------------------------------------
# 5. READING THE ANSWER'S STRUCTURE OURSELVES
# ---------------------------------------------------------------------------
# THEORY: a small model is good at judging QUALITY but poor at copying long
# passages exactly (it quotes fragments, or even the question). So the
# structure an examiner looks for is ALSO found here, directly in the answer:
# the sentences, the paragraphs, where the conclusion is, which sentences
# argue the other side, which use the case, and how long each chain of
# reasoning is. The model's quotes are only expanded to the full sentence
# they come from, so a short fragment still points at the right place.
def split_sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"'(])|\n+", text or "")
    return [p.strip() for p in parts if len(_words(p)) >= 3]


def split_paragraphs(text: str) -> List[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    if len(paragraphs) <= 1:                       # one block of text: treat each line as a paragraph
        paragraphs = [p.strip() for p in (text or "").splitlines() if p.strip()]
    return paragraphs


def expand(quote: str, answer: str) -> Optional[str]:
    """The full sentence of the answer that a (possibly short) quote comes from."""
    q = _trigrams(_words(quote))
    best, best_share = None, 0.0
    for sentence in split_sentences(answer):
        share = len(q & _trigrams(_words(sentence))) / len(q) if q else 0.0
        if share > best_share:
            best, best_share = sentence, share
    return best if best_share >= 0.6 else None


@dataclass
class Structure:
    """What the answer contains, as an examiner would check it."""
    sentences: List[str]
    paragraphs: List[str]
    context_sentences: List[str]   # use the case (names / figures / case facts)
    applied_sentences: List[str]   # use case FACTS or figures, not just the business's name
    chains: List[int]              # links of reasoning in each paragraph
    judgement: Optional[str]       # the final, overall conclusion
    support: List[str]             # sentences that justify that conclusion
    counter: Optional[str]         # a sentence that argues the other side


def read_structure(answer: str, terms: dict, judgement: str = "", support: List[str] = (),
                   counter: str = "") -> Structure:
    sentences = split_sentences(answer)
    paragraphs = split_paragraphs(answer)
    context = [x for x in sentences if in_context(x, terms)]
    # "Applied" = uses the case's FACTS or figures (not only its name). For a
    # question that names no business, every well-chosen example counts.
    applied = [x for x in context
               if not terms.get("specific", True) or set(_words(x)) & terms["facts"]
               or any(t in re.sub(r"[\s,]", "", x.lower()) for t in terms["names"] if not t.isalpha())]

    # The conclusion: the AI's choice if it is a real sentence in the last part
    # of the answer (or starts with "Overall…", "On balance…"); otherwise the
    # first concluding sentence we can find in the second half of the answer.
    chosen = expand(judgement, answer) if judgement else None
    if chosen and not (position(chosen, answer) >= 0.6 or _CONCLUDES.search(chosen)):
        chosen = None
    if chosen is None:
        chosen = next((x for x in sentences if _CONCLUDES.search(x) and position(x, answer) >= 0.5), None)

    reasons: List[str] = []
    if chosen:
        after = sentences[sentences.index(chosen):] if chosen in sentences else []
        reasons = [x for x in after if _REASON.search(x)]
        reasons += [e for e in (expand(q, answer) for q in support) if e and e not in reasons and e != chosen
                    and position(e, answer) >= position(chosen, answer)]
    other = expand(counter, answer) if counter else None
    if other is None or not _CONTRAST.search(other):
        other = next((x for x in sentences if _CONTRAST.search(x)), other)
    return Structure(sentences, paragraphs, context, applied,
                     [chain_links(p) for p in paragraphs], chosen, reasons, other)


# ---------------------------------------------------------------------------
# 6. PLACING THE ANSWER IN A LEVEL, THEN IN THE BAND
# ---------------------------------------------------------------------------
@dataclass
class Evidence:
    """The AI's reading of the answer for one AO, after the quotes were checked."""
    quotes: List[str]            # verified quotes only
    rejected: int                # quotes the AI gave that are NOT in the answer
    points: int                  # number of different points the AI says they make
    level: int                   # the level the AI suggested
    top_of_band: bool            # the AI's view: fully and securely meets that level?
    why_not_higher: str          # the AI's own explanation


def _grid_label(band: Band) -> str:
    marks = f"{band.low}–{band.high} marks" if band.low != band.high else f"{band.low} mark{'s' if band.low != 1 else ''}"
    return f"Level {band.level} ({marks})"


def _first_bullet(descriptor: str) -> str:
    parts = [p.strip() for p in re.split(r"\s*•\s*", descriptor) if p.strip()]
    return (parts[1] if len(parts) > 1 and len(parts[0].split()) <= 5 else parts[0]) if parts else descriptor


def _place(ao: str, bands: Tuple[Band, ...], ev: Evidence, terms: dict, st: "Structure") -> Tuple[int, List[str]]:
    """Return (marks, reasons) for one AO, using only the grid and checked evidence."""
    reasons: List[str] = []
    judgement, support, counter = st.judgement, st.support, st.counter
    shown = bool(ev.quotes) or (ao == "AO2" and st.context_sentences) or (ao == "AO3" and any(st.chains)) or (
        ao == "AO4" and (judgement or counter))
    if not shown:
        reasons.append(f"{ev.rejected} point{'s' if ev.rejected != 1 else ''} the marker suggested could not be found "
                       "in your answer." if ev.rejected else "No part of your answer clearly shows this skill.")
        return 0, reasons

    # Start from the AI's suggested level (never above the grid), then step
    # DOWN until every requirement in that level's descriptor is really met.
    level = max(0, min(ev.level, bands[-1].level))
    if level == 0:
        reasons.append(ev.why_not_higher or "The marker judged that this skill is not shown at a creditable level.")
    while level > 0:
        band = next(b for b in bands if b.level == level)
        d = band.descriptor
        blocked = None
        if needs_judgement(d) and not judgement:
            blocked = ("it needs a final judgement that answers the question (\"" + _first_bullet(d) + "\"), "
                       "and your answer does not reach an overall conclusion (e.g. a final paragraph starting "
                       "'Overall…' that says whether, and why).")
        elif needs_judgement(d) and not support:
            blocked = ("it needs a developed judgement: your conclusion is stated but not justified with reasons "
                       "('because…', 'it depends on…').")
        elif needs_balance(d) and needs_judgement(d) and not counter:
            blocked = "it needs evaluative comments that balance the arguments, and your answer is one-sided."
        elif ao == "AO4" and needs_context(d) and not any(in_context(x, terms) for x in [judgement] + support if x):
            blocked = ("it needs the judgement itself to be made in the context of this business: your conclusion "
                       "does not use the case (its name, people, figures or circumstances).")
        elif ao != "AO4" and needs_context(d) and not st.context_sentences:
            blocked = "it needs your points to be applied to the case business, not explained in general terms."
        elif ao == "AO1" and is_developed(d) and not counts_points(d) and min(ev.points, len(st.sentences)) < 2:
            blocked = "developed knowledge needs at least two accurate, relevant points of knowledge; your answer shows one."
        elif ao == "AO2" and is_developed(d) and not counts_points(d) and len(st.applied_sentences) < 2:
            blocked = ("developed application needs the case facts to be used at least twice (e.g. its figures, "
                       "its production methods, its customers); your answer only does this once.")
        elif ao == "AO3" and is_developed(d) and not counts_points(d) and max(st.chains, default=0) < 2:
            blocked = ("developed analysis needs a chain of at least two links (cause → impact → consequence); "
                       "your reasoning stops after one link.")
        elif ao == "AO4" and level == 1 and not (judgement or counter):
            blocked = "even limited evaluation needs a judgement or an attempt to weigh up both sides."
        if blocked is None:
            break
        reasons.append(f"Not {_grid_label(band)}: {blocked}")
        level -= 1

    if level == 0:
        return 0, reasons
    band = next(b for b in bands if b.level == level)

    # Inside the band: bottom mark by default; the top mark only when it is earned.
    marks = band.low
    if band.high > band.low:
        d = band.descriptor
        if counts_points(d):
            # "… of two points" (top of band) versus "… of one point" (bottom).
            if ao == "AO1":
                count = min(max(ev.points, 1 if ev.quotes else 0), len(st.paragraphs) or 1, 2)
            elif ao == "AO2":
                count = len({p for p in st.paragraphs if any(x in p for x in st.applied_sentences)})
            else:
                count = sum(c >= (2 if is_developed(d) else 1) for c in st.chains)
            if count >= 2:
                marks = band.high
            else:
                reasons.append(f"Bottom of {_grid_label(band)}: the top mark needs this for two separate points; "
                               "your answer only does it for one.")
        elif ao == "AO4":
            missing = [part for part, ok in (
                ("a final judgement", judgement), ("an argument for the other side", counter),
                ("at least two reasons that justify the judgement", len(support) >= 2 or not needs_judgement(d)),
                ("the marker to judge the evaluation fully secure", ev.top_of_band or not needs_judgement(d)))
                if not ok]
            if not missing:
                marks = band.high
            else:
                reasons.append(f"Bottom of {_grid_label(band)}: the top mark needs " + " and ".join(missing) + ". "
                               + (ev.why_not_higher or "").strip())
        elif ev.top_of_band and len(ev.quotes) >= 2:
            marks = band.high
        else:
            reasons.append(f"Bottom of {_grid_label(band)}: the level is reached, but not securely enough for the "
                           "top mark. " + (ev.why_not_higher or "").strip())
    return marks, reasons


def level_of(bands: Tuple[Band, ...], marks: int) -> int:
    """The level a mark falls in (0 marks = Level 0)."""
    return next((b.level for b in bands if b.low <= marks <= b.high), 0)


def enforce(audit: Dict[str, Evidence], chunk, question: str, answer: str, case_text: str,
            judgement: str, support: List[str], counter: str) -> Dict[str, Tuple[int, List[str]]]:
    """For every AO the question's grid describes: the checked mark and the reasons
    for any marks deducted. AOs without a usable grid are left out (marker._tidy
    then only applies the quote check to the AI's mark points)."""
    bands = parse_grid(chunk)
    if not bands:
        return {}
    terms = case_terms(question, chunk, case_text)
    structure = read_structure(answer, terms, judgement, support, counter)
    # If the AI gave no evidence for a skill (it happens when a small model
    # wrongly thinks the question doesn't match), start that skill at the TOP
    # level and let the grid's own rules bring it down to what the answer shows.
    fallback = lambda top: Evidence(structure.sentences[:1], 0, 1, top, False, "")
    return {ao: _place(ao, ao_bands, audit.get(ao) or fallback(ao_bands[-1].level), terms, structure)
            for ao, ao_bands in bands.items()}
