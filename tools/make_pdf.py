"""Turn a layer walkthrough (Markdown) into a PDF to study from.

    python tools/make_pdf.py docs/walkthroughs/layer-1-ingest.md

Writes docs/walkthroughs/pdf/layer-1-ingest.pdf. The PDF folder is in .gitignore: the
Markdown is the copy in git (it reads well on GitHub), and the PDF can be rebuilt any time.
Needs markdown-pdf (in requirements-dev.txt).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PDF_DIR = ROOT / "docs" / "walkthroughs" / "pdf"
CSS = """
body { font-family: sans-serif; font-size: 11pt; line-height: 1.4; }
h1 { font-size: 20pt; } h2 { font-size: 15pt; margin-top: 18pt; } h3 { font-size: 12pt; }
code { font-family: monospace; font-size: 9.5pt; background-color: #f2f2f2; }
pre { font-family: monospace; font-size: 9pt; background-color: #f2f2f2; padding: 6pt; }
table, th, td { border: 1px solid #999; border-collapse: collapse; padding: 3pt; }
blockquote { color: #444; border-left: 3px solid #bbb; padding-left: 8pt; }
"""


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    source = Path(sys.argv[1]).resolve()
    if not source.is_file():
        print(f"No such file: {source}")
        return 1
    try:
        from markdown_pdf import MarkdownPdf, Section
    except ImportError:
        print("markdown-pdf is not installed. Install the dev tools: pip install -r requirements-dev.txt")
        return 1

    text = source.read_text(encoding="utf-8")
    title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), "")
    if not title:
        title = source.stem.replace("-", " ").capitalize()
        text = f"# {title}\n\n{text}"
    # toc_level=0: no PDF bookmarks. With them, the library crashes when headings skip a level.
    pdf = MarkdownPdf(toc_level=0)
    pdf.meta["title"] = title
    pdf.add_section(Section(text), user_css=CSS)
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    target = PDF_DIR / f"{source.stem}.pdf"
    pdf.save(str(target))
    print(f"Wrote {target.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
