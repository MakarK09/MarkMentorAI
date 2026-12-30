"""Convert every PDF inside the curriculum folders listed in TARGET_FOLDERS
(past papers, mark schemes, examiner reports, case studies, textbooks) to Markdown.

Each Markdown file is written next to the PDF it came from, with the same
name and a .md extension (e.g. 9609_s26_ms_42.pdf -> 9609_s26_ms_42.md).

Usage:
    python3 src/convert_pdfs_to_markdown.py            # skip PDFs already converted
    python3 src/convert_pdfs_to_markdown.py --force    # reconvert everything

Requires: pip install "pymupdf4llm==0.0.17"
"""

import argparse
import sys
from pathlib import Path

import pymupdf4llm

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CURRICULUM_DIR = PROJECT_ROOT / "curicullum"
# Textbooks are converted so students can read and search them in the Library.
# They are never used to award marks (see MARKING_DOC_TYPES in config.py).
TARGET_FOLDERS = {"past_papers", "mark_schemes", "examiner_reports", "case_study", "textbooks"}


def find_pdfs(root):
    """Yield every PDF whose parent folder is one of TARGET_FOLDERS."""
    for pdf in sorted(root.rglob("*")):
        if pdf.is_file() and pdf.suffix.lower() == ".pdf" and pdf.parent.name in TARGET_FOLDERS:
            yield pdf


def convert(pdf_path, force=False):
    """Convert one PDF to Markdown. Returns True if a file was written."""
    md_path = pdf_path.with_suffix(".md")
    if md_path.exists() and not force:
        return False
    markdown = pymupdf4llm.to_markdown(str(pdf_path), show_progress=False)
    md_path.write_text(markdown, encoding="utf-8")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="overwrite existing .md files")
    parser.add_argument("--root", type=Path, default=CURRICULUM_DIR, help="folder to search (default: curicullum/)")
    args = parser.parse_args()

    converted = skipped = failed = 0
    for pdf in find_pdfs(args.root):
        rel = pdf.relative_to(args.root)
        try:
            if convert(pdf, force=args.force):
                converted += 1
                print(f"converted  {rel}")
            else:
                skipped += 1
                print(f"skipped    {rel} (already has .md)")
        except Exception as exc:
            failed += 1
            print(f"FAILED     {rel}: {exc}", file=sys.stderr)

    print(f"\nDone: {converted} converted, {skipped} skipped, {failed} failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
