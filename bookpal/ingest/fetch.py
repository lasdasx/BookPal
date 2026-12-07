"""Stage 1: download a book from Project Gutenberg and strip the Gutenberg header and footer.

The raw download is kept in books/<slug>/raw/ (not committed). The cleaned text, which has
no Project Gutenberg branding or licence, is written to books/<slug>/source.txt.
"""

import re
import unicodedata
import urllib.request

from bookpal.books import Book

URL = "https://www.gutenberg.org/cache/epub/{id}/pg{id}.txt"
START_RE = re.compile(r"^\*\*\* ?START OF (THE|THIS) PROJECT GUTENBERG EBOOK.*\*\*\*\s*$", re.M)
END_RE = re.compile(r"^\*\*\* ?END OF (THE|THIS) PROJECT GUTENBERG EBOOK.*\*\*\*\s*$", re.M)


def download(book: Book, force: bool = False) -> str:
    if book.gutenberg_id is None:
        raise SystemExit(f"{book.title} was added from a file, not Project Gutenberg: run `bookpal build {book.slug}`")
    if force or not book.raw_path.exists():
        book.raw_path.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(URL.format(id=book.gutenberg_id), headers={"User-Agent": "bookpal-ingest"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            book.raw_path.write_bytes(resp.read())
    return book.raw_path.read_text(encoding="utf-8-sig")


def strip_gutenberg(raw: str) -> str:
    """Return only the book body between the START and END markers, with normalised line endings."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    start, end = START_RE.search(text), END_RE.search(text)
    if not start or not end or end.start() <= start.end():
        raise ValueError("Could not find the Project Gutenberg START/END markers")
    body = text[start.end() : end.start()]
    body = unicodedata.normalize("NFC", body)
    if "gutenberg" in body.lower():
        raise ValueError("The stripped body still mentions Project Gutenberg; check the markers")
    lines = [line.rstrip() for line in body.split("\n")]
    return "\n".join(lines).strip("\n") + "\n"


def run(book: Book, force: bool = False) -> None:
    raw = download(book, force=force)
    source = strip_gutenberg(raw)
    book.source_path.parent.mkdir(parents=True, exist_ok=True)
    book.source_path.write_text(source, encoding="utf-8")
    print(f"fetch: {book.source_path.relative_to(book.dir.parent.parent)} "
          f"({len(source.split()):,} words, {len(source):,} chars)")
