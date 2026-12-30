"""
config.py — STEP 0: the settings every other file reads.
=========================================================

THEORY (for beginners)
----------------------
A "config" (configuration) file keeps all the values you might want to change
in ONE place. Instead of writing the folder path or the AI model name in five
different files, every file imports it from here. If you ever move the
curriculum folder or switch model, you change one line, not ten.

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    config.py  (you are here — just constants, no logic)
        │
        ├──► knowledge_framework.py  uses CURRICULUM_DIR, EXAM_BOARD_NAMES, DOC_TYPES
        ├──► chunker.py              uses MAX_GENERAL_GUIDANCE_CHARS
        ├──► retriever.py            uses TOP_K_* and MARKING_DOC_TYPES
        ├──► marker.py               uses MODEL, EFFORT, MAX_TOKENS, ASSESSMENT_OBJECTIVES
        └──► app.py                  uses everything above to draw the screens
"""

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# 1. WHERE THE DATA LIVES
# ---------------------------------------------------------------------------
# Path(__file__) is the path of THIS file (src/config.py).
# .resolve() turns it into a full absolute path, and .parent goes up one folder.
# So .parent.parent is the project root: business_ai_tool/
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# The folder that holds every exam board's documents. (The folder name is
# spelled "curicullum" on disk, so we must spell it the same way here.)
# os.environ.get(...) lets you point the app at a different folder without
# editing code, e.g. `CURRICULUM_DIR=/path/to/test/data streamlit run src/app.py`.
CURRICULUM_DIR = Path(os.environ.get("CURRICULUM_DIR", PROJECT_ROOT / "curicullum"))

# Where student accounts and marked answers are saved (see database.py).
# The data/ folder is listed in .gitignore, so student data never goes to GitHub.
DATABASE_PATH = Path(os.environ.get("DATABASE_PATH", PROJECT_ROOT / "data" / "app.db"))

# The subject this app marks. The folder layout already has a subject level
# (…/grade-13/business/…), so adding "economics" later only needs new folders
# plus a change here (or a dropdown in app.py).
DEFAULT_SUBJECT = "business"

# ---------------------------------------------------------------------------
# 2. THE "OKF" VOCABULARY — names the Organised Knowledge Framework understands
# ---------------------------------------------------------------------------
# Folder name on disk  ──►  friendly name shown to students.
# A board whose folder is not listed here still works: the app just shows the
# folder name. To add a board, create curicullum/<board>/grade-NN/business/...
# and (optionally) add a friendly name here.
EXAM_BOARD_NAMES = {
    "CIE": "Cambridge International (CIE)",
    "aqa": "AQA",
    "OCR": "OCR",
    "pearson_edexcel": "Pearson Edexcel",
}

# Boards students can actually use right now. Boards that have folders but
# aren't listed here (AQA, OCR, Pearson Edexcel) are empty PLACEHOLDERS: the
# app shows them as "coming soon" instead of offering them in menus.
# To switch a board on, add its PDFs and then add its folder name here.
ACTIVE_BOARDS = ["CIE"]

# Every kind of document folder that can sit inside a subject folder,
# with a friendly label and an icon for the Library screen.
DOC_TYPES = {
    "past_papers": ("Past papers", "📝"),
    "case_study": ("Case studies / inserts", "🗂️"),
    "mark_schemes": ("Mark schemes", "✅"),
    "examiner_reports": ("Examiner reports", "🔎"),
    "specification": ("Specification", "📘"),
    "textbooks": ("Textbooks", "📚"),
}

# The document types the MARKER is allowed to learn from. The brief says marks
# must come only from mark schemes and examiner reports, so textbooks and the
# specification are browsable in the Library but never used to award marks.
MARKING_DOC_TYPES = ("mark_schemes", "examiner_reports")

# Documents that give CONTEXT for a question (the exam paper itself and any
# case-study insert it refers to, e.g. "Refer to lines 33–35"). They are shown
# to the AI so it understands the question, but marks still come only from
# MARKING_DOC_TYPES.
CONTEXT_DOC_TYPES = ("past_papers", "case_study")

# ---------------------------------------------------------------------------
# 3. RETRIEVAL SETTINGS (the "R" in RAG — see retriever.py)
# ---------------------------------------------------------------------------
# How many mark-scheme questions to hand to the AI when the student has NOT
# told us exactly which question they answered. More = better chance the right
# one is included, but more text for the AI to read.
TOP_K_MARK_SCHEME = 4
# How many examiner-report passages to add for extra advice.
TOP_K_EXAMINER_REPORT = 3
# Mark schemes start with general guidance and "level" grids. We include that
# text, but cap its length so one very long document cannot crowd out the rest.
MAX_GENERAL_GUIDANCE_CHARS = 25_000
# Same idea for the question paper (it holds the case study the question uses).
MAX_QUESTION_PAPER_CHARS = 60_000
# A separate cap for a case-study insert (case_study/ folder), so a long
# question paper can never squeeze out the case the question is about.
# Cambridge inserts are about 6,000–8,000 characters.
MAX_CASE_STUDY_CHARS = 20_000

# Papers whose case study is printed in a SEPARATE insert instead of inside
# the question paper: syllabus -> paper numbers. For Cambridge 9609 that is
# paper 3 only (9609_s26_qp_31 + case_study/9609_s26_in_31). Papers 1, 2
# and 4 carry their case inside the question paper. The app warns when one
# of these papers has no insert in the library yet.
PAPERS_WITH_SEPARATE_CASE_STUDY = {"9609": ("3",)}

# ---------------------------------------------------------------------------
# 4. AI MODEL SETTINGS (the "G" in RAG — see marker.py)
# ---------------------------------------------------------------------------
# WHICH AI writes the feedback? Two "providers" are supported:
#   "ollama" — a FREE model running on this computer through Ollama
#              (https://ollama.com). Nothing leaves your machine, no API key.
#   "claude" — Anthropic's Claude API (paid, needs an API key, more accurate).
# The default is "ollama". To switch, start the app with e.g.
#   LLM_PROVIDER=claude .venv/bin/streamlit run src/app.py
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "ollama").strip().lower()

# --- 4a. Local model (Ollama + Qwen) -----------------------------------------
# Where the Ollama program listens. It runs in the background after you
# install it, always on this address unless you changed it.
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
# Which model to use. "qwen3:4b" (≈2.6 GB download) fits comfortably in 8 GB
# of RAM. With 16 GB or more, "qwen3:8b" or "qwen3:14b" mark more accurately.
# Download a model once with:  ollama pull qwen3:4b
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:4b")
# The model's "context window": how many tokens (≈¾ of a word each) it can
# read + write in one go. Bigger = more evidence fits, but uses MORE MEMORY:
# the model keeps a "KV cache" (its working memory) for every token of the
# window, reserved in advance. Measured on an 8 GB MacBook with qwen3:4b:
#     16,384 tokens → 5.4 GB, only 85% fits on the GPU → the rest runs on the
#                     CPU and squeezes RAM: the whole laptop freezes
#      8,192 tokens → 3.9 GB, 100% on the GPU → smooth
# A real marking prompt is only ~2,500–3,700 tokens, so 8,192 leaves room for
# the reply. marker.py also trims the evidence if a prompt would not fit.
OLLAMA_CONTEXT_TOKENS = int(os.environ.get("OLLAMA_CONTEXT_TOKENS", "8192"))
# The longest reply allowed (tokens). A full report is ~1,000–2,000 tokens;
# the cap stops a model that gets stuck repeating itself from running forever.
OLLAMA_MAX_REPLY_TOKENS = int(os.environ.get("OLLAMA_MAX_REPLY_TOKENS", "3000"))
# How long Ollama keeps the model in memory after a marking, so the NEXT one
# starts instantly. Afterwards the memory is given back to the laptop.
OLLAMA_KEEP_ALIVE = os.environ.get("OLLAMA_KEEP_ALIVE", "3m")
# Characters per token, used to estimate a prompt's size before sending it.
# Measured: 4.4 for these mark schemes; 4.0 is a safe (slightly pessimistic) guess.
CHARS_PER_TOKEN = 4.0
# Qwen3 can "think out loud" before answering. That improves judgement but is
# much slower on a laptop, so it is off by default. Set OLLAMA_THINK=1 to try it.
OLLAMA_THINK = os.environ.get("OLLAMA_THINK", "0") == "1"
# Seconds to wait for a reply. Local models are slower than the cloud: a
# full marking report can take a few minutes on a laptop.
OLLAMA_TIMEOUT_SECONDS = 900

# A small local model reads far less text than Claude, so when it is in use we
# send a SMALLER evidence pack (see retriever.py): fewer candidate questions,
# a shorter slice of the question paper, and no long "general guidance"
# section (each question already carries its own mark grid — see chunker.py).
if LLM_PROVIDER == "ollama":
    TOP_K_MARK_SCHEME = 3
    TOP_K_EXAMINER_REPORT = 2
    MAX_QUESTION_PAPER_CHARS = 8_000
    MAX_CASE_STUDY_CHARS = 8_000
    INCLUDE_GENERAL_GUIDANCE = False
else:
    INCLUDE_GENERAL_GUIDANCE = True

# --- 4b. Claude API (only used when LLM_PROVIDER = "claude") -----------------
# Claude Opus 5.5 is Anthropic's current default model.
MODEL = "claude-opus-5-5"
# "effort" tells the model how hard to think. Marking is judgement-heavy, so
# "high" is a good balance of accuracy and cost. Options: low, medium, high,
# xhigh, max.
EFFORT = "high"
# The longest reply (in tokens; one token is roughly 3/4 of a word) we allow.
MAX_TOKENS = 16_000

# ---------------------------------------------------------------------------
# 5. ASSESSMENT OBJECTIVES — the four skills examiners reward
# ---------------------------------------------------------------------------
# Used by marker.py (to instruct the AI) and app.py (to label the results).
ASSESSMENT_OBJECTIVES = {
    "AO1": ("Knowledge", "Knowing and understanding business terms, concepts and theories."),
    "AO2": ("Application", "Applying that knowledge to the business in the question (using its context)."),
    "AO3": ("Analysis", "Developing chains of reasoning: causes, effects and consequences."),
    "AO4": ("Evaluation", "Weighing up arguments and reaching a supported judgement or conclusion."),
}
