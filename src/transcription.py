"""
transcription.py — photo of an exam question ➜ editable text.
==============================================================

THEORY (for beginners)
----------------------
Students often have the question on paper. Instead of typing it, they can
upload a photo on the "Mark an answer" screen. This file hands the photo to
the vision pipeline that already exists in vision/transcribe.py (a Qwen
vision model running locally through Ollama), and returns plain text.

The text is NOT sent to the marker straight away: views/mark.py puts it in
the "exam question" box, so the student can check and correct it first. The
marking pipeline (retriever ➜ marker) is unchanged; it simply receives the
question text as before.

    uploaded photo ─► transcribe_question() ─► vision/transcribe.py
                                                 load_image()   HEIC/JPEG/PNG ➜ JPEG
                                                 transcribe()   ① Qwen-VL first draft
                                                 judge()        ② optional double-check
                   ◄─ text ◄─────────────────────────────────────┘
                   ─► "exam question" box (editable) ─► Next ─► marking as before

Needs Ollama with a vision model, once:   ollama pull qwen3-vl:4b
If it isn't available, a friendly TranscriptionError explains what to do,
and the student can still type the question by hand.
"""

import sys
import tempfile
from pathlib import Path

from config import PROJECT_ROOT

# vision/ is a folder of scripts, not a package, so we add it to the import path.
sys.path.insert(0, str(PROJECT_ROOT / "vision"))
import transcribe as vision  # noqa: E402  (vision/transcribe.py)

# File types the uploader accepts (the same ones the vision script can read).
IMAGE_TYPES = ["png", "jpg", "jpeg", "webp", "heic", "heif"]


class TranscriptionError(Exception):
    """A message that is safe to show to the student."""


def transcribe_question(image_bytes: bytes, file_name: str, double_check: bool = False) -> str:
    """Return the text in the photo. With double_check, one "LLM as a judge"
    round (zoomed strips, see vision/transcribe.py) checks the draft against
    the image and fixes what it finds (slower)."""
    suffix = Path(file_name).suffix.lower() or ".jpg"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"question{suffix}"
        path.write_bytes(image_bytes)
        try:
            page = vision.load_page(path)
        except Exception:
            raise TranscriptionError("That image couldn't be opened. Try a PNG or JPEG photo.")
    try:
        text = vision.transcribe(page)
        if double_check and text.strip():
            _score, issues = vision.judge_page(page, text)
            if issues:
                text, _log = vision.apply_fixes(page, text, issues)
    except vision.VisionError as error:
        raise TranscriptionError(str(error))
    except Exception as error:  # e.g. Ollama not installed at all
        raise TranscriptionError(f"Transcription failed ({error}). You can still type the question.")
    finally:
        _unload_vision_model()
    return text.strip()


def _unload_vision_model() -> None:
    """Give the vision model's memory (≈3.5–4.5 GB) back straight away.
    Otherwise Ollama keeps it loaded for 5 minutes, and pressing "Mark my
    answer" would load the marking model ON TOP of it: on an 8 GB laptop
    that means swapping to disk and freezing."""
    try:
        import ollama
        ollama.Client(host=vision.OLLAMA_HOST).generate(model=vision.VISION_MODEL, keep_alive=0)
    except Exception:
        pass  # a tidy-up only
