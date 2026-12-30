"""
grade_keywords.py — a keyword library that says which GRADE (and topic) a
piece of Business writing belongs to.
=========================================================================

THEORY (for beginners)
----------------------
Each grade studies different topics. In Cambridge International AS & A Level
Business (9609):
  • Grade 12 = AS Level  (syllabus topics 1–5: enterprise, motivation,
    the marketing mix, production methods, break-even, cash flow…)
  • Grade 13 = A Level   (topics 6–11, built on AS: elasticity, investment
    appraisal (NPV, ARR), gearing, lean production, strategy, crisis
    management…)

So the WORDS a student uses are a clue to the grade: an answer that talks
about "net present value" and "gearing" is A Level work, while "overdraft"
and "Maslow" are AS. This file is that clue list: for every board → grade →
topic, the key terms an examiner would expect. Matching them is called
"keyword classification": no AI needed, fast, and every decision can be
explained ("Grade 13 because you used: NPV, ARR").

The terms were chosen from the 9609 syllabus topic list and then CHECKED
against the questions in this app's papers: every grade 12 mark-scheme
question and every grade 13 question-paper question was run through
detect_grade(). Terms the AS papers actually examine (e.g. "merger",
"workforce planning") were moved to grade 12, so none of the 575 AS
questions is mis-tagged as A Level.

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    question_finder.py ─► detect_grade(answer)  "your answer reads like Grade 13"
                       ─► topic_of(question)    the topic tag on each found question
    views/mark.py      shows both as tags on the "Find your question" step

TO ADD A GRADE OR BOARD
-----------------------
Add an entry to GRADE_KEYWORDS (and a label in GRADE_LABELS). Keep each term
lower-case. Put a term under the LOWEST grade that teaches it: a later grade
can still use it, but it is the earlier grade's evidence.
Grades with an empty list (e.g. CIE grades 10–11, which have no content in the
app yet) are simply never suggested.
"""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Dict, Iterable, List, Optional, Tuple

# A friendly name for each grade, shown in tags such as "Grade 12 · AS Level".
GRADE_LABELS: Dict[str, Dict[int, str]] = {
    "CIE": {10: "IGCSE", 11: "IGCSE", 12: "AS Level", 13: "A Level"},
}

# board → grade → topic → key terms (lower-case; phrases are fine).
GRADE_KEYWORDS: Dict[str, Dict[int, Dict[str, List[str]]]] = {
    "CIE": {
        10: {},  # IGCSE Business (0450): add terms when its papers are added
        11: {},
        # ---------------- AS Level (syllabus topics 1–5) ----------------
        12: {
            "Enterprise & business structure": [
                "entrepreneur", "entrepreneurship", "enterprise", "business plan", "primary sector",
                "secondary sector", "tertiary sector", "quaternary sector", "public sector", "private sector",
                "sole trader", "partnership", "private limited company", "public limited company", "franchise",
                "co-operative", "cooperative", "social enterprise", "limited liability", "unlimited liability",
                "size of a business", "small business", "family business", "added value", "opportunity cost",
                "dynamic business environment", "multinational", "merger", "takeover", "hostile takeover",
                "joint venture", "horizontal integration", "vertical integration", "conglomerate",
            ],
            "Objectives & stakeholders": [
                "smart objectives", "business objectives", "mission statement", "corporate social responsibility",
                "csr", "triple bottom line", "stakeholder", "shareholders", "profit maximisation",
            ],
            "Human resources": [
                "motivation", "maslow", "herzberg", "taylor", "mayo", "mcclelland", "vroom", "hygiene factors",
                "hierarchy of needs", "financial motivator", "non-financial motivator", "piece rate", "commission",
                "fringe benefits", "job enrichment", "job rotation", "job enlargement", "empowerment", "teamwork",
                "recruitment", "selection", "assessment centre", "induction training", "on-the-job training",
                "off-the-job training", "labour turnover", "labour productivity", "absenteeism", "trade union",
                "collective bargaining", "leadership style", "autocratic", "democratic", "laissez-faire",
                "emotional intelligence", "functions of management", "fayol", "mintzberg", "status",
                "workforce planning", "employee participation",
            ],
            "Marketing": [
                "marketing mix", "4ps", "7ps", "mass market", "mass marketing", "niche market", "niche marketing",
                "market segmentation", "segment", "market research", "primary research", "secondary research",
                "primary market research", "secondary market research", "qualitative data", "quantitative data",
                "sampling", "questionnaire", "focus group", "market share", "market growth", "price skimming",
                "penetration pricing", "cost-based pricing", "cost plus", "mark-up", "competitive pricing",
                "dynamic pricing", "psychological pricing", "product life cycle", "extension strategy",
                "boston matrix", "cash cow", "question mark", "unique selling point", "usp", "branding",
                "packaging", "promotion", "above the line", "below the line", "channel of distribution",
                "customer relationship marketing", "demand", "supply", "equilibrium price",
                "new product development",
            ],
            "Operations": [
                "job production", "batch production", "flow production", "mass production", "mass customisation",
                "labour intensive", "capital intensive", "productivity", "capacity utilisation",
                "maximum capacity", "outsourcing", "inventory", "buffer inventory", "just-in-time", "jit",
                "quality control", "quality assurance", "total quality management", "tqm",
                "economies of scale", "diseconomies of scale",
            ],
            "Finance & accounting": [
                "source of finance", "sources of finance", "overdraft", "bank loan", "loan", "share capital",
                "retained profit", "venture capital", "crowdfunding", "leasing", "hire purchase", "trade credit",
                "debt factoring", "microfinance", "working capital", "cash flow", "cash flow forecast",
                "closing balance", "opening balance", "break-even", "breakeven", "margin of safety",
                "contribution", "contribution per unit", "fixed cost", "variable cost", "total cost",
                "budget", "variance", "favourable", "adverse", "income statement",
                "statement of financial position", "current ratio", "acid test", "liquidity", "gross profit",
                "profit margin", "revenue",
            ],
        },
        # ---------------- A Level (syllabus topics 6–11) ----------------
        13: {
            "External environment": [
                "pest", "pestle", "economic growth", "recession", "inflation", "deflation", "exchange rate",
                "interest rate", "unemployment", "fiscal policy", "monetary policy", "supply-side",
                "globalisation", "free trade", "protectionism", "tariff", "quota", "exports",
                "imports", "trade bloc", "economic factors",
            ],
            "Business strategy": [
                "swot", "strategic management", "corporate strategy", "business strategy", "porter",
                "five forces", "generic strategies", "cost leadership", "differentiation strategy",
                "ansoff", "ansoff matrix", "market development", "diversification", "blue ocean",
                "core competence", "competitive advantage", "force field analysis", "decision tree",
                "expected value", "contingency planning", "crisis management", "scenario planning",
                "corporate culture", "change management", "knowledge management", "acquisition",
                "strategic alliance",
            ],
            "Organisation & HRM": [
                "human resource management strategy", "flexible workforce",
                "zero hours", "organisational structure", "delayer", "delayering", "span of control",
                "chain of command", "hierarchy", "centralisation", "decentralisation", "decentralising",
                "matrix structure", "management by objectives", "works council",
            ],
            "Marketing analysis": [
                "price elasticity", "price elasticity of demand", "ped", "income elasticity",
                "income elasticity of demand", "yed", "promotional elasticity", "marketing strategy",
                "sales forecasting", "forecasting sales", "moving average", "extrapolation", "correlation",
                "international marketing", "e-commerce",
            ],
            "Operations strategy": [
                "lean production", "kaizen", "kanban", "cell production", "location", "relocation",
                "industrial location", "offshoring", "reshoring", "network analysis", "critical path",
                "float time", "research and development", "enterprise resource planning", "erp",
                "inventory turnover", "capacity planning",
            ],
            "Finance strategy": [
                "investment appraisal", "payback", "payback period", "accounting rate of return", "arr",
                "net present value", "npv", "discounted cash flow", "discount factor",
                "internal rate of return", "irr", "gearing", "gearing ratio", "return on capital employed",
                "roce", "dividend yield", "dividend cover", "price earnings", "p/e ratio",
                "receivables days", "payables days", "rate of inventory turnover", "inventory valuation",
                "valuing inventory",
                "depreciation", "accounting data", "finance and accounting strategy", "window dressing",
            ],
        },
    },
}


# ---------------------------------------------------------------------------
# MATCHING
# ---------------------------------------------------------------------------
def _normalise(text: str) -> str:
    """Lower-case, unify dashes/quotes, and put spaces back where PDF text
    glued words together, so 'break-even' matches 'break even' and 'breakeven'."""
    text = text.lower().replace("–", "-").replace("’", "'")
    text = re.sub(r"[^a-z0-9/'\-]+", " ", text)
    return f" {text.strip()} "


@lru_cache(maxsize=None)
def _patterns(board: str) -> List[Tuple[int, str, str, "re.Pattern"]]:
    """Every (grade, topic, term, compiled pattern) for one board. A term must
    match whole words: 'arr' must not match inside 'carry'. Hyphens and spaces
    are interchangeable, and a plural 's' is allowed."""
    found = []
    for grade, topics in GRADE_KEYWORDS.get(board, {}).items():
        for topic, terms in topics.items():
            for term in terms:
                body = re.escape(term).replace(r"\-", r"[\s\-]?").replace(r"\ ", r"[\s\-]")
                found.append((grade, topic, term, re.compile(rf"(?<![a-z0-9]){body}s?(?![a-z0-9])")))
    return found


def matched_terms(board: str, text: str) -> List[Tuple[int, str, str]]:
    """All (grade, topic, term) whose term appears in the text."""
    clean = _normalise(text)
    return [(grade, topic, term) for grade, topic, term, pattern in _patterns(board) if pattern.search(clean)]


@dataclass
class GradeGuess:
    """detect_grade()'s answer: the most likely grade and why."""
    grade: Optional[int]                      # None = not enough evidence
    confidence: float                         # 0–1: share of the evidence that points to this grade
    evidence: List[str] = field(default_factory=list)          # the terms that pointed to it
    scores: Dict[int, float] = field(default_factory=dict)     # evidence per grade


def detect_grade(board: str, text: str, grades: Iterable[int]) -> GradeGuess:
    """Guess which of `grades` a piece of writing belongs to.

    Each matched term is one vote for its grade; longer, more specific terms
    ("net present value") count a little more than short ones ("loan").
    confidence = this grade's votes ÷ all votes, so 0.9 means "almost every
    clue points here" and 0.5 means "the clues are split".
    """
    grades = set(grades)
    scores: Dict[int, float] = {}
    evidence: Dict[int, List[str]] = {}
    for grade, _topic, term in matched_terms(board, text):
        if grade not in grades:
            continue
        weight = 1.0 + 0.5 * (term.count(" ") + term.count("-"))  # phrases are stronger clues
        scores[grade] = scores.get(grade, 0) + weight
        evidence.setdefault(grade, []).append(term)
    if not scores:
        return GradeGuess(None, 0.0)
    best = max(scores, key=lambda g: (scores[g], g))
    return GradeGuess(best, scores[best] / sum(scores.values()), evidence[best], scores)


def topic_of(board: str, text: str) -> Optional[str]:
    """The topic with the most matched terms (longest terms win ties), used as
    the topic tag on a found question. None if nothing matches."""
    counts: Dict[str, float] = {}
    for _grade, topic, term in matched_terms(board, text):
        counts[topic] = counts.get(topic, 0) + 1 + 0.01 * len(term)
    return max(counts, key=counts.get) if counts else None


def grade_label(board: str, grade: int) -> str:
    """'Grade 12 · AS Level' (or just 'Grade 12' if the board has no label)."""
    name = GRADE_LABELS.get(board, {}).get(grade)
    return f"Grade {grade} · {name}" if name else f"Grade {grade}"
