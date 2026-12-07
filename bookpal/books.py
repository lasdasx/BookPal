"""The books BookPal knows about, and where each one's files live.

A book is a folder books/<slug>/ holding a book.json:

  {"title": ..., "author": ...,
   "gutenberg_id": 2852,            only for books fetched from Project Gutenberg (`bookpal ingest`)
   "extract_model": "haiku",        the model for each pipeline stage; the extraction run's folder is
   "verify_model": "haiku",         extracted/<extract_model>/
   "added": true}                   a book a reader added (`bookpal add`, or the library page); it may be removed

There is no list in the code: every folder with a book.json is a book.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BOOKS_DIR = REPO_ROOT / "books"
DEFAULT_MODEL = "haiku"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")


@dataclass(frozen=True)
class Book:
    slug: str
    title: str
    author: str
    gutenberg_id: int | None = None
    extract_model: str = DEFAULT_MODEL
    verify_model: str = DEFAULT_MODEL
    added: bool = False
    root: Path = BOOKS_DIR

    @property
    def dir(self) -> Path:
        return self.root / self.slug

    @property
    def meta_path(self) -> Path:
        return self.dir / "book.json"

    @property
    def raw_path(self) -> Path:
        return self.dir / "raw" / f"pg{self.gutenberg_id}.txt"

    @property
    def source_path(self) -> Path:
        return self.dir / "source.txt"

    @property
    def sections_path(self) -> Path:
        return self.dir / "sections.json"

    @property
    def status_path(self) -> Path:
        return self.dir / "status.json"

    @property
    def paragraphs_path(self) -> Path:
        return self.dir / "paragraphs.json"

    @property
    def passages_path(self) -> Path:
        return self.dir / "passages.json"

    @property
    def embeddings_path(self) -> Path:
        return self.dir / "embeddings.npy"

    @property
    def embeddings_meta_path(self) -> Path:
        return self.dir / "embeddings.meta.json"

    @property
    def run_name(self) -> str:
        """The extraction run's folder under extracted/."""
        return self.extract_model

    @property
    def built(self) -> bool:
        """The graph is there for the viewer and the chat."""
        return (self.dir / "book.rl").exists() and (self.dir / "graph.json").exists()

    def meta(self) -> dict:
        out = {"title": self.title, "author": self.author, "extract_model": self.extract_model,
               "verify_model": self.verify_model}
        if self.gutenberg_id is not None:
            out["gutenberg_id"] = self.gutenberg_id
        if self.added:
            out["added"] = True
        return out


def read_book(folder: Path) -> Book:
    meta = json.loads((folder / "book.json").read_text(encoding="utf-8"))
    return Book(slug=folder.name, title=meta["title"], author=meta.get("author") or "Unknown",
                gutenberg_id=meta.get("gutenberg_id"), extract_model=meta.get("extract_model", DEFAULT_MODEL),
                verify_model=meta.get("verify_model", DEFAULT_MODEL), added=bool(meta.get("added")),
                root=folder.parent)


def write_book(book: Book) -> None:
    book.dir.mkdir(parents=True, exist_ok=True)
    book.meta_path.write_text(json.dumps(book.meta(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def all_books(root: Path = BOOKS_DIR) -> list[Book]:
    """Every book, by title."""
    found = [read_book(d) for d in sorted(root.iterdir()) if (d / "book.json").is_file() and SLUG_RE.match(d.name)] \
        if root.is_dir() else []
    return sorted(found, key=lambda b: b.title.lower())


def get_book(slug: str, root: Path = BOOKS_DIR) -> Book:
    folder = root / slug
    if not SLUG_RE.match(slug) or not (folder / "book.json").is_file():
        known = ", ".join(b.slug for b in all_books(root)) or "none yet (add one with `bookpal add <file>`)"
        raise SystemExit(f"Unknown book {slug!r}. Known books: {known}")
    return read_book(folder)


def new_slug(title: str, root: Path = BOOKS_DIR) -> str:
    """A folder name from the title ('The Time Machine' -> 'time-machine'), unused in `root`."""
    words = re.sub(r"[^a-z0-9]+", " ", title.lower()).split()
    if len(words) > 1 and words[0] in {"the", "a", "an"}:
        words = words[1:]
    base = "-".join(words)[:40].strip("-") or "book"
    slug, n = base, 2
    while (root / slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug
