"""The whole pipeline for one book, start to finish: `bookpal add` and `bookpal build`, and the library page
of `bookpal serve`, which runs `bookpal build` as a child process.

  add(file)            import an EPUB or text file into books/<slug>/: raw/original.<ext>, sections.json (each
                       section marked as story or not) and book.json. State: "choosing".
  choose(book, story)  which sections are the story: writes source.txt.
  build(book)          split, embed, extract, verify, load. Each stage skips work already done (extraction and
                       verification keep every chapter's result), so a build that stopped, on a usage limit or
                       Ctrl+C, picks up where it left off.

status.json says where a book is:
  {"state": "choosing" | "building" | "failed" | "ready", "stage", "step", "steps", "pid", "error", "updated"}
A "building" status whose process has gone is reported as "stopped". A book with no status.json (one built
before this file existed, like Hound) is "ready" if its graph is there.
"""

import json
import os
import shutil
import time
from dataclasses import replace
from pathlib import Path

from bookpal.books import BOOKS_DIR, DEFAULT_MODEL, Book, new_slug, write_book
from bookpal.ingest import importer

STAGES = ["split", "embed", "extract", "verify", "load"]
STAGE_LABELS = {"split": "Splitting the text into passages", "embed": "Indexing the passages for search",
                "extract": "Reading the chapters", "verify": "Checking what was read against the text",
                "load": "Building the graph"}
# Rough share of a build's time per stage (Hound, Haiku throughout: extract 21 min, verify 10 min).
WEIGHTS = {"split": 0.01, "embed": 0.04, "extract": 0.62, "verify": 0.31, "load": 0.02}
MINUTES_PER_1000_WORDS = 0.55   # Hound: 59k words in about 32 minutes with Haiku


# ---------------------------------------------------------------- status

def read_status(book: Book) -> dict:
    """Where the book is, with "stopped" for a build whose process has gone."""
    try:
        status = json.loads(book.status_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"state": "ready" if book.built else "new"}
    if status.get("state") == "building" and not alive(status.get("pid")):
        status = {**status, "state": "stopped"}
    return status


def write_status(book: Book, **status) -> dict:
    status = {**status, "updated": time.strftime("%Y-%m-%dT%H:%M:%S")}
    tmp = book.status_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(book.status_path)
    return status


def alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A finished child of `bookpal serve` that has not been reaped is a zombie: not alive.
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


def progress(status: dict) -> float:
    """How far a build is, 0 to 1."""
    if status.get("state") == "ready":
        return 1.0
    stage = status.get("stage")
    if stage not in STAGES:
        return 0.0
    done = sum(WEIGHTS[s] for s in STAGES[: STAGES.index(stage)])
    steps = status.get("steps") or 0
    part = (max(0, (status.get("step") or 1) - 1) / steps) if steps else 0
    return round(done + WEIGHTS[stage] * part, 3)


def summary(book: Book) -> dict:
    """What the library page shows for a book."""
    status = read_status(book)
    out = {"slug": book.slug, "title": book.title, "author": book.author, "added": book.added,
           "models": {"extract": book.extract_model, "verify": book.verify_model},
           **{k: status.get(k) for k in ("state", "stage", "step", "steps", "error", "started")},
           "stage_label": STAGE_LABELS.get(status.get("stage")), "progress": progress(status)}
    if book.passages_path.exists() and out["state"] == "ready":
        data = json.loads(book.passages_path.read_text(encoding="utf-8"))
        out["chapters"] = len(data["chapters"])
        out["words"] = sum(c["words"] for c in data["chapters"])
    return out


# ---------------------------------------------------------------- add and choose

def add(file: Path, title: str | None = None, author: str | None = None, slug: str | None = None,
        model: str = DEFAULT_MODEL, root: Path = BOOKS_DIR) -> Book:
    """Import a reader's ebook as a new book, waiting for its sections to be confirmed."""
    file = Path(file)
    found = importer.read(file)
    title = (title or found.title or file.stem.replace("_", " ")).strip()
    book = Book(slug=slug or new_slug(title, root), title=title, author=(author or found.author or "Unknown").strip(),
                extract_model=model, verify_model=model, added=True, root=root)
    if book.dir.exists():
        raise SystemExit(f"books/{book.slug} already exists: choose another --slug")
    (book.dir / "raw").mkdir(parents=True)
    # The folder holds the book's text: keep it out of git.
    (book.dir / ".gitignore").write_text("# A book added with `bookpal add`: it holds the book's text, so git "
                                         "ignores the whole folder.\n*\n", encoding="utf-8")
    shutil.copyfile(file, book.dir / "raw" / ("original" + file.suffix.lower()))
    write_book(book)
    save_sections(book, found.sections)
    write_status(book, state="choosing")
    return book


def save_sections(book: Book, sections: list[importer.Section]) -> None:
    book.sections_path.write_text(json.dumps({"sections": importer.to_json(sections)}, ensure_ascii=False) + "\n",
                                  encoding="utf-8")


def load_sections(book: Book) -> list[importer.Section]:
    return importer.from_json(json.loads(book.sections_path.read_text(encoding="utf-8"))["sections"])


def section_rows(book: Book) -> list[dict]:
    """The sections for the page or the terminal: no full text, only the first words."""
    rows = []
    for i, s in enumerate(load_sections(book)):
        first = " ".join(" ".join(s.paragraphs[:2]).split()[:30])
        rows.append({"index": i, "title": s.title, "words": s.words, "story": s.story, "reason": s.reason,
                     "preview": first})
    return rows


def choose(book: Book, story: list[int] | None = None, title: str | None = None, author: str | None = None) -> Book:
    """Mark which sections are the story (None: keep the marks as they are) and write source.txt."""
    sections = load_sections(book)
    if story is not None:
        bad = [i for i in story if not 0 <= i < len(sections)]
        if bad:
            raise ValueError(f"no section {bad[0]}: there are {len(sections)} (0-{len(sections) - 1})")
        for i, s in enumerate(sections):
            s.story = i in set(story)
        save_sections(book, sections)
    source = importer.compose(sections)
    if title or author:
        book = replace(book, title=(title or book.title).strip(), author=(author or book.author).strip())
        write_book(book)
    if not book.source_path.exists() or book.source_path.read_text(encoding="utf-8") != source:
        book.source_path.write_text(source, encoding="utf-8")
    write_status(book, state="ready_to_build")
    return book


def parse_indices(spec: str) -> list[int]:
    """'3-20,22' -> [3, ..., 20, 22]."""
    out: set[int] = set()
    for part in spec.replace(" ", "").split(","):
        if part:
            a, _, b = part.partition("-")
            out |= set(range(int(a), int(b or a) + 1))
    return sorted(out)


def estimate_minutes(words: int) -> int:
    return max(1, round(words / 1000 * MINUTES_PER_1000_WORDS))


# ---------------------------------------------------------------- build

def preflight(calls: bool = True, backend: str | None = None) -> str | None:
    """Why a build cannot run here, or None. Checked before any work, so nothing is spent on a build that
    cannot finish. `backend`: claude (claude -p) or openrouter (default: BOOKPAL_BACKEND)."""
    from bookpal import agent
    from bookpal.graph.load import RELATE_BIN

    if not RELATE_BIN.exists():
        return (f"{RELATE_BIN} is missing: the last stage needs the relate v1.5.0 binary there "
                "(see spikes/RESULTS.md).")
    if calls:
        return agent.backend_problem(backend)
    return None


def build(book: Book, calls: bool = True, log=print, backend: str | None = None) -> None:
    """Run every stage that is not done yet. `calls=False` refuses to call the model: every chapter must already
    have a saved result (a check that a rebuild costs nothing). `backend`: claude (claude -p on the reader's plan)
    or openrouter (default: BOOKPAL_BACKEND)."""
    from bookpal import agent

    backend = backend or agent.default_backend()
    if not book.source_path.exists():
        raise SystemExit(f"books/{book.slug}/source.txt is missing: choose the book's sections first "
                         f"(`bookpal add` does this)")
    if problem := preflight(calls, backend):
        write_status(book, state="failed", error=problem)
        raise SystemExit(problem)
    status = read_status(book)
    if status.get("state") == "building" and status.get("pid") != os.getpid():
        raise SystemExit(f"{book.title} is already being built (process {status.get('pid')}).")

    pid = os.getpid()
    started = time.time()

    def at(stage: str, step: int | None = None, steps: int | None = None) -> None:
        write_status(book, state="building", stage=stage, step=step, steps=steps, pid=pid,
                     started=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(started)))

    stage = STAGES[0]
    try:
        for stage in STAGES:
            at(stage)
            log(f"== {STAGE_LABELS[stage]} ({stage})")
            run_stage(book, stage, calls, lambda step, steps, s=stage: at(s, step, steps), backend)
    except BaseException as e:  # noqa: BLE001 - recorded for the library page, then raised again
        message = "Stopped." if isinstance(e, KeyboardInterrupt) else friendly(e)
        write_status(book, state="failed", stage=stage, error=message)
        raise
    write_status(book, state="ready", seconds=round(time.time() - started))
    log(f"{book.title} is ready ({round((time.time() - started) / 60)} min).")


def friendly(e: BaseException) -> str:
    from bookpal import agent

    text = str(e) or type(e).__name__
    if "claude -p failed" in text or "no structured output:" in text:   # claude -p's own errors (OpenRouter's are already in words)
        return agent.friendly_error(text)
    return text[:500]


def run_stage(book: Book, stage: str, calls: bool, step, backend: str = "claude") -> None:
    from bookpal.extract import extract, verify
    from bookpal.graph import load
    from bookpal.ingest import embed, split

    if stage == "split":
        if not book.passages_path.exists() or book.passages_path.stat().st_mtime < book.source_path.stat().st_mtime:
            split.run(book)
    elif stage == "embed":
        try:
            embed.check(book)
        except (FileNotFoundError, ValueError, KeyError):
            embed.run(book)
    elif stage == "extract":
        n = len(json.loads(book.passages_path.read_text(encoding="utf-8"))["chapters"])
        extract.run(book, book.extract_model, list(range(1, n + 1)), progress=step, calls=calls, backend=backend)
    elif stage == "verify":
        verify.run(book, book.run_name, model=book.verify_model, progress=step, calls=calls, backend=backend)
    elif stage == "load":
        load.run(book, book.run_name)


def remove(book: Book) -> None:
    """Delete a book the reader added, with everything made from it."""
    if not book.added:
        raise ValueError(f"{book.title} came with BookPal and cannot be removed here.")
    if read_status(book).get("state") == "building":
        raise ValueError(f"{book.title} is being built: stop the build first.")
    shutil.rmtree(book.dir)

