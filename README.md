# Business AI tool: self-marking for Business students

Students paste an exam answer, say which **exam board** and **grade** it's for, and get:

- **their mark**, with a breakdown of why;
- **the marks they missed**, with what to improve and a suggested full-mark answer;
- **the topics to revise** and how they did on each skill (**AO1** Knowledge, **AO2** Application, **AO3** Analysis, **AO4** Evaluation).

Marks come **only** from the mark schemes and examiner reports in `curicullum/`. If no matching mark scheme is found, the app says so. It never guesses a mark.

> **Download it:** https://makark09.github.io/MarkMentorAI/ has step-by-step instructions for Windows, Mac and Linux.
>
> **No exam material is included.** Past papers, mark schemes and textbooks belong to their publishers, so `curicullum/` starts empty. Add your own PDFs first (see *Add content*).

## How it works: RAG + OKF

```
student answer ─► ① OKF filter ─► ② BM25 search ─► ③ AI marks    ─► results screen
                   board + grade     best-matching     from those
                   (and earlier)     mark-scheme       sources only
                                     questions
```

| Step | File | What it does |
|---|---|---|
| 0 | `src/config.py` | All settings in one place: folders, model, exam boards, AO definitions |
| 1 | `src/knowledge_framework.py` | **OKF (Organised Knowledge Framework)**: catalogues every document by board, grade, type, paper and session, and enforces "this grade **and earlier grades**" |
| 2 | `src/chunker.py` | Splits mark schemes into one chunk per question (`1(a)`, `3(c)`…), attaches each question's mark grid (level descriptors) to it, and keeps the general guidance separately |
| 3 | `src/retriever.py` | **Retrieval**: filters by the OKF, ranks chunks with BM25, and adds the question paper, case study and examiner-report advice |
| 4 | `src/marker.py` | **Generation**: sends the sources and the answer to the AI model (free local **Qwen via Ollama** by default, or the Claude API), which returns a structured `MarkingReport`. The model first quotes the evidence for each skill, then suggests marks |
| 4b | `src/strict_marking.py` | **Strict check**: reads each question's own mark grid and re-places the answer in a level. A level counts only when every requirement in its descriptor is really in the answer: a supported final judgement, the case context, two points, a two-link chain of analysis. A band's top mark needs a secure answer. Every deduction is explained under "Why marks were deducted" |
| 5 | `src/app.py` | The router: shows the public pages when logged out and the student pages when logged in |
| 6 | `src/database.py` | SQLite storage (`data/app.db`) for student accounts and every marked answer |
| 6b | `src/db_connection.py` | Chooses where to store it: the local file, or a shared PostgreSQL database when `DATABASE_URL` is set |
| 7 | `src/auth.py` | Sign-up and log-in, with salted, slow-hashed passwords |
| – | `src/views/` | One file per screen: `landing` (home page), `account` (log in / sign up), `dashboard` (progress, AO skills, topics to revise), `mark` (the marking flow), `history` (past feedback), `library`, `add_content`, `profile`. Shared code is in `shared.py` and `results.py`. |
| – | `src/convert_pdfs_to_markdown.py` | Turns PDFs into Markdown text the app can read |
| – | `src/transcription.py` | Optional: turns an uploaded photo of the question into text (via `vision/transcribe.py`, Qwen vision on Ollama), which the student edits before marking. Needs `ollama pull qwen3-vl:4b` once |
| – | `src/views/theme.py` | The look: dark green / white / gold palette, CSS, animations and shared UI pieces (with `.streamlit/config.toml`) |

Student accounts and answers are stored in `data/app.db` on this computer, unless you set up a shared online database (see **Shared accounts**). The `data/` folder is in `.gitignore`, so it is never pushed to GitHub.

Every file starts with a beginner-friendly explanation of its theory and of how it connects to the next file.

## Set up (once)

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### The AI model: free local Qwen (default)

The app marks answers with **Qwen**, a free open model that runs on your own computer through **Ollama**. No API key, no cost, and answers are marked on your own machine.

1. Download and install Ollama from <https://ollama.com/download> (Mac, Windows or Linux), then open it once. It keeps running in the background (a llama icon in the menu bar).
2. Download the Qwen model (≈2.6 GB, once) in Terminal:
   ```sh
   ollama pull qwen3:4b
   ```
3. Start the app (see **Run**). That's it.

`qwen3:4b` suits a laptop with 8 GB of RAM. With more memory, a bigger model marks more accurately: pull it, then start the app with its name, e.g. `OLLAMA_MODEL=qwen3:8b .venv/bin/streamlit run src/app.py` (16 GB RAM) or `qwen3:14b` (32 GB). Other settings (`OLLAMA_HOST`, `OLLAMA_CONTEXT_TOKENS`, `OLLAMA_THINK=1` for slower but more careful "thinking") are explained in `src/config.py`.

A local model is slower than the cloud: one answer can take a few minutes on a laptop.

### Optional: the Claude API instead

Claude marks more accurately but is paid. Create an API key at <https://platform.claude.com> (API keys), open `.streamlit/secrets.toml` and replace `PASTE-YOUR-KEY-HERE` with it:

```toml
ANTHROPIC_API_KEY = "sk-ant-..."
```

This file is in `.gitignore`, so the key is never uploaded to GitHub. Then start the app with `LLM_PROVIDER=claude .venv/bin/streamlit run src/app.py`.

## Run

From the project folder:

```sh
.venv/bin/streamlit run src/app.py
```

The app opens in your browser at <http://localhost:8501>.

## Shared accounts (free online database)

By default, accounts exist only on this computer. With a shared database, students can use the same account on any computer running the app, and invite each other by username on the **Friends** page.

1. Create a free PostgreSQL database at <https://neon.tech> (or <https://supabase.com>: use its **Session pooler** address).
2. Copy the connection address, which starts with `postgresql://`, and add it to `.streamlit/secrets.toml`:
   ```toml
   DATABASE_URL = "postgresql://..."
   ```
3. Copy the accounts and answers already on this computer (once): `.venv/bin/python src/copy_to_shared_database.py`
4. Restart the app.

**Keep `DATABASE_URL` private.** It contains the database password, and anyone who has it can read and change every account. Only put it on computers you run yourself. Other students should open the app in their browser, not run their own copy.

If the online database can't be reached, the app says so. It never switches to the local file, so answers can't end up in the wrong place. To go back to local accounts, remove the line.

Test both kinds: `.venv/bin/python -m unittest tests.test_shared_database -v` (PostgreSQL needs `TEST_DATABASE_URL`, see the file).

## Add content

No coding is needed. The app reads the folder structure:

```
curicullum/<exam board>/grade-<N>/business/<type>/<file>.pdf
types: past_papers · case_study · mark_schemes · examiner_reports · specification · textbooks
```

1. Put the PDF in the right folder and keep the exam board's file name (for Cambridge: `9609_s26_ms_11`, `9609_s26_qp_11`, `9609_s26_er`). Matching names are how a mark scheme is linked to its question paper.
2. In the app, open **Add content**, then press **Convert new PDFs** and **Refresh library**. You can also run `.venv/bin/python src/convert_pdfs_to_markdown.py` from the terminal.

**Paper 3 case studies (grade 13).** Paper 3's case study is a separate insert in `case_study/`, while its questions are in `past_papers/`. The two are paired only when everything except the code matches: `past_papers/9609_s26_qp_31` ↔ `case_study/9609_s26_in_31` (same syllabus, session, year, paper and variant). Another variant (`in_32`), year (`s25`) or session (`w26`) never matches. Papers 1, 2 and 4 carry their case inside the question paper. If a paper 3 question paper or insert is missing, the app says so instead of borrowing another one.

Higher grades automatically see everything in lower grades. Mark schemes belong in the grade of the students who sit that paper. For example, AS papers 1 and 2 go in grade 12, so grade-12 students can be marked on them.

## Extend

- **New exam board:** add `curicullum/<board>/grade-10…13/business/…` folders and a friendly name in `EXAM_BOARD_NAMES` (`config.py`). If the board's file names encode the paper or session, add a parser to `FILENAME_PARSERS` in `knowledge_framework.py`.
- **New subject:** add `curicullum/<board>/grade-N/<subject>/` and change `DEFAULT_SUBJECT`, or add a subject menu.
- **Better search:** the `Retriever` class is the only place that knows how ranking works, so it can be swapped for embeddings without changing the other files.
