"""
vision/transcribe.py — turn a photo of handwriting into text with Qwen vision,
then check that text with an "LLM as a judge" before writing the final version.
================================================================================

HOW TO RUN (from the project folder)
------------------------------------
    .venv/bin/python vision/transcribe.py                 # every image in vision/
    .venv/bin/python vision/transcribe.py vision/IMG_9171.HEIC

The results go into vision/output/:
    <image name>.md    the final transcription + the judge's validation report
    <image name>.json  every round (draft, issues found, corrections), for checking

You need Ollama running with a Qwen vision model downloaded, once:
    ollama pull qwen3-vl:4b-instruct

THEORY (for beginners)
----------------------
1. VISION-LANGUAGE MODELS (VLMs). A normal LLM only reads text. A VLM such as
   Qwen3-VL also has an "image encoder": it cuts the picture into small
   squares (patches), turns each patch into numbers the language model
   understands, and lets the model "read" the picture as if it were extra
   words. So we send an image plus an instruction ("transcribe this") and get
   text back. It runs locally through Ollama, like the marking model.

2. WHY A SECOND PASS? One transcription pass makes typical mistakes: it skips
   a short phrase, "corrects" a word to a more familiar one, misses tick
   marks and crossings-out, or turns a word in another alphabet into
   look-alike Latin letters. Nobody checks it.

3. LLM AS A JUDGE. We ask the model a DIFFERENT question in separate calls:
   not "write the text" but "here is the page and a transcription — act as a
   strict examiner and list every difference". Checking is easier than
   writing, so a judge catches slips the writer made. The judge must answer in
   a fixed JSON form (the Verdict class): a score and a list of issues, each
   saying what the transcription has and what the image really shows. That's
   the same "structured output" idea src/marker.py uses for marking.

4. ZOOMING IN. A whole phone photo shrunk to fit the model is small: a tick,
   a "~" or a crossed-out word may be only a few pixels. So the judge doesn't
   look at the whole page once — it looks at the page in overlapping
   horizontal STRIPS, each enlarged to the model's full resolution (about 3×
   bigger). Same model, much more detail per word. This is how the judge
   recovers details the first pass lost.

5. FIXING AND RE-CHECKING. Each issue names the exact wrong text, so most
   fixes are a simple find-and-replace done by Python (reliable, nothing
   invented). Issues that can't be placed that way (e.g. a phrase missing
   entirely) go to a "reviser" call that sees the full page. The new version
   is judged again (fresh strips), up to MAX_ROUNDS times, and the version
   with the fewest remaining issues is output.

6. GUARDING AGAINST A BAD JUDGE. Small judges sometimes report "issues" where
   the old and new text are identical, or score 10/10 while listing problems.
   We throw away no-change issues and never let the score claim more than the
   issue list supports.

HOW THE FUNCTIONS CONNECT
-------------------------
    main()                       finds the images, then for each one:
      └─ process_image(path)
           ├─ load_page()          HEIC/JPEG/PNG ➜ upright full-size picture
           ├─ transcribe()         ① Qwen-VL writes the first draft (whole page)
           ├─ judge_page()         ② for each zoomed strip ➜ judge_strip()
           │    └─ apply_fixes()   ③ find-and-replace, then revise for the rest
           │    ↺ repeat ②–③ on the new version, up to MAX_ROUNDS
           ├─ pick the version with the fewest remaining issues
           └─ save_results()       writes output/<name>.md and .json
    _chat() is the one place that talks to Ollama.
"""

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Literal, Optional, Tuple

import httpx
import ollama
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, ValidationError

# ---------------------------------------------------------------------------
# 0. SETTINGS (each can be changed with an environment variable)
# ---------------------------------------------------------------------------
VISION_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = VISION_DIR / "output"
IMAGE_TYPES = {".heic", ".heif", ".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}

OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
# The model that READS the image. Use an "-instruct" version: plain
# "qwen3-vl:4b" is the THINKING version, which writes hundreds of hidden
# reasoning words before every answer (and ignores think=False) — on a laptop
# that turns one call into 10+ minutes. qwen3-vl:4b-instruct (≈3.3 GB) fits
# in 8 GB of RAM; with 16 GB+ use qwen3-vl:8b-instruct for better reading.
VISION_MODEL = os.environ.get("VISION_MODEL", "qwen3-vl:4b-instruct")
# The JUDGE must see the image too, so it is also a vision model. A DIFFERENT
# (ideally bigger) model gives a more independent check; by default it is the
# same one, because two vision models don't fit in 8 GB of RAM.
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", VISION_MODEL)
# Every picture sent to the model is resized so its longest side is at most
# this many pixels (~1,500 image tokens; Qwen reads 32 px squares).
MAX_IMAGE_SIDE = int(os.environ.get("VISION_MAX_SIDE", "1280"))
# The judge's zoom: the page is cut into this many overlapping strips.
STRIPS = int(os.environ.get("VISION_STRIPS", "3"))
STRIP_OVERLAP = 0.15  # neighbouring strips share 15%, so no line is cut in half unseen
# Judge → fix → judge again, at most this many times.
MAX_ROUNDS = int(os.environ.get("VISION_MAX_ROUNDS", "2"))
# Context window = image + instructions + transcription + reply. Memory grows
# with it: on an 8 GB Mac a 16k window pushed the model out of GPU memory and
# made it ~10× slower, so it's kept just big enough.
CONTEXT_TOKENS = int(os.environ.get("VISION_CONTEXT", "6144"))
TIMEOUT_SECONDS = 1200
# The longest reply allowed, in tokens. A safety net: at temperature 0 a small
# model can get stuck repeating a line forever; this stops it.
MAX_REPLY_TOKENS = {"transcribe": 1500, "judge": 1500, "revise": 1500}


class VisionError(Exception):
    """A friendly error message for the person running the script."""


# ---------------------------------------------------------------------------
# 1. IMAGES — load the photo once, then make the pictures the model sees
# ---------------------------------------------------------------------------
def load_page(path: Path) -> Image.Image:
    """Open any photo as an upright, full-size picture.

    iPhones save HEIC, which Pillow can't open, and store "which way up" as a
    separate tag. macOS's built-in `sips` converts to JPEG and applies that
    tag. Elsewhere, Pillow does it (HEIC then needs: pip install pillow-heif).
    """
    if path.suffix.lower() in {".heic", ".heif"} and shutil.which("sips"):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "page.jpg"
            subprocess.run(["sips", "-s", "format", "jpeg", str(path), "--out", str(out)],
                           check=True, capture_output=True)
            image = Image.open(out)
            image.load()  # read it now, before the temporary folder is deleted
            # sips copies the "which way up" tag but doesn't turn the pixels,
            # so exif_transpose() turns the picture upright.
            return ImageOps.exif_transpose(image).convert("RGB")
    if path.suffix.lower() in {".heic", ".heif"}:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    return ImageOps.exif_transpose(Image.open(path)).convert("RGB")


def to_jpeg(image: Image.Image) -> bytes:
    """Resize (longest side ≤ MAX_IMAGE_SIDE) and encode as JPEG bytes for Ollama."""
    copy = image.copy()
    copy.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    buffer = io.BytesIO()
    copy.save(buffer, "JPEG", quality=92)
    return buffer.getvalue()


def strips(image: Image.Image) -> List[Tuple[str, bytes]]:
    """Cut the page into STRIPS overlapping horizontal bands, top to bottom.

    Each band is resized to the SAME maximum size as the whole page, so its
    writing appears about STRIPS× larger to the model: the "zoom".
    """
    width, height = image.size
    band = height / (STRIPS - (STRIPS - 1) * STRIP_OVERLAP)
    step = band * (1 - STRIP_OVERLAP)
    result = []
    for k in range(STRIPS):
        top = int(k * step)
        bottom = min(height, int(top + band))
        position = "top" if k == 0 else "bottom" if k == STRIPS - 1 else "middle"
        result.append((f"{position} part (section {k + 1} of {STRIPS})",
                       to_jpeg(image.crop((0, top, width, bottom)))))
    return result


# ---------------------------------------------------------------------------
# 2. TALKING TO OLLAMA — one helper used by every step
# ---------------------------------------------------------------------------
def _chat(model: str, system: str, prompt: str, image: bytes, schema: Optional[dict] = None,
          max_tokens: int = 1500) -> str:
    """Send one instruction + one image to a vision model and return its text.

    `images=[...]` attaches the picture. `format=schema` (judge only) forces
    the reply to be JSON in the Verdict shape. temperature 0 = always pick the
    most likely word: no creativity wanted. stream=True sends the reply a few
    words at a time, so we can print progress dots on a slow laptop.
    """
    client = ollama.Client(host=OLLAMA_HOST, timeout=TIMEOUT_SECONDS)
    request = dict(
        model=model,
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": prompt, "images": [image]}],
        options={"temperature": 0, "num_ctx": CONTEXT_TOKENS, "num_predict": max_tokens},
        format=schema,
        think=False,  # no hidden "thinking" (only matters for thinking models)
        stream=True,
    )
    text, reason, count = "", None, 0
    try:
        try:
            stream = client.chat(**request)
            first = next(stream)
        except ollama.ResponseError as error:
            # Some model versions don't accept the `think` switch at all.
            if "think" not in str(error.error).lower():
                raise
            request.pop("think")
            stream = client.chat(**request)
            first = next(stream)
        for part in _chain(first, stream):
            text += part.message.content or ""
            count += 1
            if count % 40 == 0:
                print(".", end="", flush=True)
            if part.done:
                reason = part.done_reason
    except ConnectionError:
        raise VisionError("Couldn't reach Ollama. Open the Ollama app, then run this again.")
    except ollama.ResponseError as error:
        if error.status_code == 404:
            raise VisionError(f"The model '{model}' isn't downloaded. Run: ollama pull {model}")
        raise VisionError(f"Ollama returned an error: {error.error}")
    except httpx.TimeoutException:
        raise VisionError("The model took too long. Close other apps to free memory, or lower VISION_MAX_SIDE.")
    if count >= 40:
        print(flush=True)
    if reason == "length":
        raise VisionError(f"The reply hit the {max_tokens}-token limit (the model may be repeating itself). "
                          "Try again, or raise MAX_REPLY_TOKENS.")
    if not text.strip():
        raise VisionError(f"'{model}' returned no text. If it is a 'thinking' model, use an -instruct version.")
    return text.strip()


def _chain(first, rest):
    """Yield the first streamed piece, then the rest (we read the first piece
    early, to catch the 'doesn't support think' error before streaming)."""
    yield first
    if not first.done:
        yield from rest


# ---------------------------------------------------------------------------
# 3. STEP ①: TRANSCRIPTION (whole page)
# ---------------------------------------------------------------------------
# These conventions are shared by the transcriber, the judge and the reviser,
# so all three describe the page the same way and can be compared fairly.
CONVENTIONS = """Transcription conventions:
- Copy the words EXACTLY as written: keep spelling, abbreviations, capitals and punctuation (e.g. "!!!", "~"). Do not correct, translate or summarise. Names and acronyms must match the letters on the page.
- One output line per numbered item: if an item's writing continues onto the next ruled line, join it into the same output line with a space. A separate note in brackets on its own line stays on its own line.
- Keep every language in its own alphabet: Russian/Cyrillic stays Cyrillic, never Latin look-alike letters.
- Crossed-out text: ~~like this~~. A tick/check mark next to an item: put ✓ at the end of that item's line.
- The title/header goes on the first line. A signature: [signature].
- Unreadable text: [illegible]. If unsure of a word, give your best reading followed by [?].
- Ignore printed ruling lines, margins and the background."""

TRANSCRIBE_SYSTEM = ("You are a meticulous transcriber of handwritten documents. Output only the transcription, "
                     "as plain text, with nothing before or after it.\n\n" + CONVENTIONS)
TRANSCRIBE_PROMPT = "Transcribe all handwritten and printed text in this image, from top to bottom."


def transcribe(page: Image.Image) -> str:
    return _chat(VISION_MODEL, TRANSCRIBE_SYSTEM, TRANSCRIBE_PROMPT, to_jpeg(page),
                 max_tokens=MAX_REPLY_TOKENS["transcribe"])


# ---------------------------------------------------------------------------
# 4. STEP ②: THE JUDGE (LLM as a judge), one zoomed strip at a time
# ---------------------------------------------------------------------------
class Issue(BaseModel):
    """One difference between the image and the transcription."""
    kind: Literal["missing", "misread", "invented", "mark", "language"] = Field(
        description="missing = words in the image absent from the transcription; misread = wrong letters/word/"
                    "number/name; invented = text not in the image; mark = tick, crossing-out, bracket or symbol "
                    "wrong or absent; language = non-Latin writing (e.g. Cyrillic) rendered in the wrong alphabet.")
    item: str = Field(description="Which line, e.g. 'item 3' or 'title'.")
    transcribed: str = Field(description="The exact wrong text copied from the transcription "
                                         "(for 'missing': the words just BEFORE the gap).")
    correct: str = Field(description="What that same text should be, as seen in the image "
                                     "(for 'missing': those same words followed by the missing words).")


class Verdict(BaseModel):
    issues: List[Issue] = Field(description="Every difference for lines visible in this image section. Empty if none.")
    score: int = Field(description="Accuracy of the transcription for this section, 1 (poor) to 10 (perfect).")


JUDGE_SYSTEM = (
    "You are a strict examiner checking a transcription of a photographed handwritten page. You are shown ONE "
    "zoomed-in horizontal section of the page and the transcription of the WHOLE page. Check only the lines "
    "visible in your section, letter by letter. Look hard for details that are easy to lose: a missing word or "
    "phrase within a line, names and acronyms (each letter), numbers and symbols such as '~', brackets and "
    "'!!!', crossed-out words, tick marks (which items have one), and non-Latin writing such as Russian. "
    "Report only differences you can actually see — if the transcription is right, return no issues. "
    "Never report an issue where 'transcribed' and 'correct' are the same.\n\n" + CONVENTIONS)


def judge_strip(strip_name: str, strip: bytes, transcription: str) -> Verdict:
    prompt = (f"This image is the {strip_name} of the page, enlarged. Check the transcription below for the "
              f"lines visible in this section and fill in the verdict.\n\n<transcription>\n{transcription}\n"
              "</transcription>")
    raw = _chat(JUDGE_MODEL, JUDGE_SYSTEM, prompt, strip, schema=Verdict.model_json_schema(),
                max_tokens=MAX_REPLY_TOKENS["judge"])
    try:
        return Verdict.model_validate_json(raw)
    except ValidationError:
        raise VisionError("The judge's reply couldn't be read as JSON. Try again.")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def judge_page(page: Image.Image, transcription: str) -> Tuple[int, List[Issue]]:
    """Judge every strip and combine the results.

    Returns (score, issues). Guards against a weak judge (theory point 6):
      • issues whose 'transcribed' and 'correct' are the same are dropped;
      • the same issue seen in two overlapping strips is kept once;
      • the score is the lowest strip score, and is capped at 8 while any real
        issue remains — a judge can't call a page perfect AND list problems.
    """
    issues: List[Issue] = []
    seen = set()
    scores = []
    for name, strip in strips(page):
        print(f"     checking the {name}…", flush=True)
        verdict = judge_strip(name, strip, transcription)
        scores.append(min(max(verdict.score, 1), 10))
        for issue in verdict.issues:
            key = (_norm(issue.transcribed), _norm(issue.correct))
            if key[0] == key[1] or not key[1] or key in seen:
                continue
            seen.add(key)
            issues.append(issue)
    score = min(scores) if scores else 1
    if issues:
        score = min(score, 8)
    return score, issues


# ---------------------------------------------------------------------------
# 5. STEP ③: APPLYING THE JUDGE'S FIXES
# ---------------------------------------------------------------------------
REVISE_SYSTEM = ("You correct transcriptions of handwritten pages. You are given the page image, the current "
                 "transcription and a list of problems a checker reported. Fix each problem ONLY if the image "
                 "supports it; ignore any that the image contradicts. Change nothing else. Output only the full "
                 "corrected transcription.\n\n" + CONVENTIONS)


def apply_fixes(page: Image.Image, transcription: str, issues: List[Issue]) -> Tuple[str, List[str]]:
    """Return (new transcription, log of what was changed).

    Find-and-replace first: if the exact wrong text appears exactly once, swap
    it for the correct text. Anything that can't be placed that way is sent to
    the reviser, which sees the full page and the remaining issues.
    """
    text, log, leftover = transcription, [], []
    for issue in issues:
        if issue.transcribed and text.count(issue.transcribed) == 1:
            text = text.replace(issue.transcribed, issue.correct)
            log.append(f"{issue.item}: “{issue.transcribed}” → “{issue.correct}” ({issue.kind})")
        else:
            leftover.append(issue)
    if leftover:
        problems = "\n".join(f"- {i.item} ({i.kind}): has “{i.transcribed}”, image shows “{i.correct}”"
                             for i in leftover)
        prompt = f"<transcription>\n{text}\n</transcription>\n\nReported problems:\n{problems}"
        print("     revising the problems that need the full page…", flush=True)
        revised = _chat(VISION_MODEL, REVISE_SYSTEM, prompt, to_jpeg(page), max_tokens=MAX_REPLY_TOKENS["revise"])
        if revised.strip() and revised.strip() != text.strip():
            text = revised
            log += [f"{i.item}: revised with the full page ({i.kind}: “{i.correct}”)" for i in leftover]
    return text, log


# ---------------------------------------------------------------------------
# 6. THE PIPELINE — ① draft ➜ ② judge (zoomed) ➜ ③ fix ➜ repeat ➜ save the best
# ---------------------------------------------------------------------------
def process_image(path: Path) -> dict:
    print(f"\n📷 {path.name}")
    page = load_page(path)

    print(f"  ① Transcribing with {VISION_MODEL}…", flush=True)
    draft = transcribe(page)
    text = draft
    rounds = []
    for number in range(1, MAX_ROUNDS + 2):  # the extra round only judges the last fix
        print(f"  ② Judge round {number} ({JUDGE_MODEL}, {STRIPS} zoomed strips)…", flush=True)
        score, issues = judge_page(page, text)
        entry = {"round": number, "judged_text": text, "score": score,
                 "issues": [i.model_dump() for i in issues], "fixes": []}
        rounds.append(entry)
        print(f"     score {score}/10, {len(issues)} issue(s)")
        if not issues or number > MAX_ROUNDS:
            break
        print("  ③ Applying fixes…", flush=True)
        new_text, entry["fixes"] = apply_fixes(page, text, issues)
        if new_text.strip() == text.strip():
            break  # nothing could be fixed; judging the same text again won't help
        text = new_text

    # Output the version with the fewest remaining issues (then highest score,
    # then the later round, which already includes earlier fixes).
    best = min(rounds, key=lambda r: (len(r["issues"]), -r["score"], -r["round"]))
    result = {"image": path.name, "vision_model": VISION_MODEL, "judge_model": JUDGE_MODEL,
              "first_draft": draft, "rounds": rounds, "final_round": best["round"],
              "final_score": best["score"], "final_transcription": best["judged_text"],
              "remaining_issues": best["issues"]}
    save_results(path, result)
    return result


def save_results(path: Path, result: dict) -> None:
    """Write <name>.md (for people) and <name>.json (every detail) to output/."""
    OUTPUT_DIR.mkdir(exist_ok=True)
    (OUTPUT_DIR / f"{path.stem}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [f"# Transcription of {path.name}", "",
             "```text", result["final_transcription"], "```", "",
             "## Validation (LLM as a judge)", "",
             f"- Transcribed by `{result['vision_model']}`, checked by `{result['judge_model']}` "
             f"on {STRIPS} zoomed-in strips of the page.",
             f"- Final version: round {result['final_round']}, judge score **{result['final_score']}/10**.", ""]
    for r in result["rounds"]:
        lines.append(f"**Round {r['round']}**: score {r['score']}/10, {len(r['issues'])} issue(s) found")
        for issue in r["issues"]:
            was = f"“{issue['transcribed']}”" if issue["transcribed"] else "(nothing)"
            lines.append(f"- *{issue['kind']}* in {issue['item']}: {was} → “{issue['correct']}”")
        if r["fixes"]:
            lines.append("  Fixes applied:")
            lines += [f"  - {fix}" for fix in r["fixes"]]
        lines.append("")
    if result["remaining_issues"]:
        lines += ["## Possible remaining issues in the final version", ""]
        lines += [f"- {i['item']}: “{i['transcribed']}” may be “{i['correct']}”" for i in result["remaining_issues"]]
    (OUTPUT_DIR / f"{path.stem}.md").write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Transcribe handwriting with Qwen vision + an LLM judge.")
    parser.add_argument("images", nargs="*", type=Path, help="Image files (default: every image in vision/).")
    args = parser.parse_args()
    images = args.images or sorted(p for p in VISION_DIR.iterdir() if p.suffix.lower() in IMAGE_TYPES)
    if not images:
        sys.exit(f"No images found in {VISION_DIR}")
    for path in images:
        try:
            result = process_image(path)
        except VisionError as error:
            sys.exit(f"❌ {error}")
        print(f"\n✅ Final transcription (judge score {result['final_score']}/10), "
              f"saved to vision/output/{path.stem}.md:\n")
        print(result["final_transcription"])


if __name__ == "__main__":
    main()
