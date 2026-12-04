"""The books BookPal knows about, and where each one's files live."""

from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BOOKS_DIR = REPO_ROOT / "books"


@dataclass(frozen=True)
class Book:
    slug: str
    gutenberg_id: int
    title: str
    author: str

    @property
    def dir(self) -> Path:
        return BOOKS_DIR / self.slug

    @property
    def raw_path(self) -> Path:
        return self.dir / "raw" / f"pg{self.gutenberg_id}.txt"

    @property
    def source_path(self) -> Path:
        return self.dir / "source.txt"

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


CATALOG = {
    b.slug: b
    for b in [
        Book("hound", 2852, "The Hound of the Baskervilles", "Arthur Conan Doyle"),
    ]
}


def get_book(slug: str) -> Book:
    try:
        return CATALOG[slug]
    except KeyError:
        raise SystemExit(f"Unknown book {slug!r}. Known books: {', '.join(CATALOG)}") from None
