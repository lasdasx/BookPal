"""Stage 2: split the cleaned text into chapters, paragraphs and passages.

A passage is a run of whole paragraphs adding up to about TARGET_WORDS words. It never crosses
a chapter. A paragraph is cut (at sentence ends) only when it is longer than MAX_WORDS on its own.
Each passage gets a global `order`, which is what a reader's bookmark points at.

Outputs:
  paragraphs.json  every paragraph, with a global id and its chapter
  passages.json    chapters (with their passage ranges) and passages
"""

import json
import re
import statistics
from dataclasses import asdict, dataclass

from bookpal.books import Book

TARGET_WORDS = 150   # close a passage once it reaches this size
MAX_WORDS = 250      # never grow a passage past this by adding another paragraph
MIN_TAIL_WORDS = 60  # a chapter's last passage smaller than this is merged into the one before
MERGE_LIMIT = 320    # ...but only if the merged passage stays under this

CONTENTS_RE = re.compile(r"^\s*Chapter\s+(\d+)\.?\s+(\S.*?)\s*$")
HEADING_RE = re.compile(r"^Chapter\s+(\d+)\.\s*$")
END_MARK = "THE END"

# Words that end in a full stop without ending a sentence.
ABBREVIATIONS = {"mr", "mrs", "messrs", "dr", "st", "mt", "esq", "rev", "capt", "col", "gen", "no", "vol", "ch"}
SENTENCE_END_RE = re.compile(r"[.!?][”’\"')\]]*\s+(?=[“‘\"'(\[A-Z_—])")


@dataclass
class Chapter:
    n: int
    title: str
    first_passage: int = 0
    last_passage: int = 0
    words: int = 0


@dataclass
class Paragraph:
    id: int
    chapter: int
    text: str
    words: int


@dataclass
class Passage:
    id: str
    order: int
    chapter: int
    paragraph_ids: list[int]
    words: int
    text: str


@dataclass
class _Unit:
    """A whole paragraph, or one sentence-aligned piece of a long one."""
    paragraph_id: int
    text: str
    words: int


def word_count(text: str) -> int:
    return len(text.split())


def join_lines(block: str) -> str:
    """Unwrap a hard-wrapped paragraph. Em-dashes at a line break join without a space."""
    out = ""
    for line in (l.strip() for l in block.split("\n")):
        if not line:
            continue
        if not out:
            out = line
        elif out.endswith("—") or line.startswith("—"):
            out += line
        else:
            out += " " + line
    return re.sub(r"[ \t]+", " ", out)


def parse_chapters(source: str) -> tuple[list[Chapter], dict[int, str], dict[int, str]]:
    """Return (chapters, body text per chapter, contents-list titles per chapter)."""
    lines = source.split("\n")
    headings = [i for i, line in enumerate(lines) if HEADING_RE.match(line)]
    if not headings:
        raise ValueError("No chapter headings found")

    contents = {}
    for line in lines[: headings[0]]:
        if m := CONTENTS_RE.match(line):
            contents[int(m.group(1))] = m.group(2)

    chapters, bodies = [], {}
    for k, start in enumerate(headings):
        n = int(HEADING_RE.match(lines[start]).group(1))
        end = headings[k + 1] if k + 1 < len(headings) else len(lines)
        j = start + 1
        while j < end and not lines[j].strip():
            j += 1
        title = lines[j].strip()
        chapters.append(Chapter(n=n, title=title))
        bodies[n] = "\n".join(lines[j + 1 : end])
    return chapters, bodies, contents


def split_paragraphs(body: str) -> list[str]:
    paras = [join_lines(b) for b in re.split(r"\n\s*\n", body)]
    return [p for p in paras if p]


def split_sentences(text: str) -> list[str]:
    sentences, start = [], 0
    for m in SENTENCE_END_RE.finditer(text):
        before = text[start : m.start() + 1]
        last_word = re.sub(r"[^A-Za-z.]", "", before.split()[-1]) if before.split() else ""
        bare = last_word.rstrip(".").lower()
        # "Mr." "Dr." and initials such as "J." or "M.R.C.S." do not end a sentence.
        if bare in ABBREVIATIONS or re.fullmatch(r"([A-Za-z]\.)+", last_word or "x"):
            continue
        sentences.append(text[start : m.end()].strip())
        start = m.end()
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def units_for(paragraph: Paragraph) -> list[_Unit]:
    if paragraph.words <= MAX_WORDS:
        return [_Unit(paragraph.id, paragraph.text, paragraph.words)]
    pieces: list[list[str]] = [[]]
    for sentence in split_sentences(paragraph.text):
        if pieces[-1] and word_count(" ".join(pieces[-1])) >= TARGET_WORDS:
            pieces.append([])
        pieces[-1].append(sentence)
    if len(pieces) > 1 and word_count(" ".join(pieces[-1])) < MIN_TAIL_WORDS:
        pieces[-2].extend(pieces.pop())
    return [_Unit(paragraph.id, " ".join(p), word_count(" ".join(p))) for p in pieces]


def pack(units: list[_Unit]) -> list[list[_Unit]]:
    groups: list[list[_Unit]] = []
    current: list[_Unit] = []
    size = 0
    for u in units:
        if current and size + u.words > MAX_WORDS:
            groups.append(current)
            current, size = [], 0
        current.append(u)
        size += u.words
        if size >= TARGET_WORDS:
            groups.append(current)
            current, size = [], 0
    if current:
        groups.append(current)
    if len(groups) > 1:
        tail = sum(u.words for u in groups[-1])
        prev = sum(u.words for u in groups[-2])
        if tail < MIN_TAIL_WORDS and tail + prev <= MERGE_LIMIT:
            groups[-2].extend(groups.pop())
    return groups


def render(group: list[_Unit]) -> str:
    """Pieces of the same paragraph join with a space; different paragraphs with a blank line."""
    out = group[0].text
    for prev, u in zip(group, group[1:]):
        out += (" " if u.paragraph_id == prev.paragraph_id else "\n\n") + u.text
    return out


def build(source: str) -> tuple[list[Chapter], list[Paragraph], list[Passage], dict[int, str]]:
    chapters, bodies, contents = parse_chapters(source)
    paragraphs: list[Paragraph] = []
    passages: list[Passage] = []
    for ch in chapters:
        texts = split_paragraphs(bodies[ch.n])
        if ch is chapters[-1] and texts and texts[-1].strip() == END_MARK:
            texts.pop()
        ch_paras = []
        for t in texts:
            p = Paragraph(id=len(paragraphs) + 1, chapter=ch.n, text=t, words=word_count(t))
            paragraphs.append(p)
            ch_paras.append(p)
        units = [u for p in ch_paras for u in units_for(p)]
        ch.first_passage = len(passages) + 1
        for group in pack(units):
            order = len(passages) + 1
            text = render(group)
            passages.append(Passage(
                id=f"P{order:04d}", order=order, chapter=ch.n,
                paragraph_ids=sorted({u.paragraph_id for u in group}),
                words=word_count(text), text=text,
            ))
        ch.last_passage = len(passages)
        ch.words = sum(p.words for p in ch_paras)
    return chapters, paragraphs, passages, contents


def check(chapters: list[Chapter], paragraphs: list[Paragraph], passages: list[Passage],
          contents: dict[int, str]) -> list[str]:
    """Raise on anything structurally wrong; return warnings worth a look."""
    errors, warnings = [], []

    numbers = [c.n for c in chapters]
    if numbers != list(range(1, len(chapters) + 1)):
        errors.append(f"chapter numbers are not 1..{len(chapters)}: {numbers}")
    if contents:
        for c in chapters:
            if contents.get(c.n) != c.title:
                errors.append(f"chapter {c.n} title {c.title!r} differs from contents {contents.get(c.n)!r}")
        if set(contents) != set(numbers):
            errors.append(f"contents lists chapters {sorted(contents)}, text has {numbers}")

    if [p.order for p in passages] != list(range(1, len(passages) + 1)):
        errors.append("passage orders are not contiguous")
    if len({p.id for p in passages}) != len(passages):
        errors.append("duplicate passage ids")

    # Nothing lost, duplicated or reordered: the passages' words are exactly the paragraphs' words.
    if " ".join(p.text for p in passages).split() != " ".join(p.text for p in paragraphs).split():
        errors.append("passage text does not reproduce the paragraph text word for word")

    para_chapter = {p.id: p.chapter for p in paragraphs}
    for psg in passages:
        if {para_chapter[i] for i in psg.paragraph_ids} != {psg.chapter}:
            errors.append(f"{psg.id} crosses a chapter boundary")
    for c in chapters:
        if c.first_passage > c.last_passage:
            errors.append(f"chapter {c.n} has no passages")

    for psg in passages:
        if psg.words > MERGE_LIMIT:
            warnings.append(f"{psg.id} (ch {psg.chapter}) has {psg.words} words")
        if psg.words < 25:
            warnings.append(f"{psg.id} (ch {psg.chapter}) has only {psg.words} words")
        if re.search(r"Chapter\s+\d+\.", psg.text):
            warnings.append(f"{psg.id} contains a chapter heading")

    if errors:
        raise ValueError("split check failed:\n  " + "\n  ".join(errors))
    return warnings


def run(book: Book) -> None:
    source = book.source_path.read_text(encoding="utf-8")
    chapters, paragraphs, passages, contents = build(source)
    warnings = check(chapters, paragraphs, passages, contents)

    book.paragraphs_path.write_text(json.dumps(
        {"book": book.slug, "paragraphs": [asdict(p) for p in paragraphs]},
        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    book.passages_path.write_text(json.dumps(
        {"book": book.slug, "title": book.title, "author": book.author,
         "target_words": TARGET_WORDS,
         "chapters": [asdict(c) for c in chapters],
         "passages": [asdict(p) for p in passages]},
        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    sizes = [p.words for p in passages]
    print(f"split: {len(chapters)} chapters, {len(paragraphs):,} paragraphs, {len(passages)} passages")
    print(f"       passage words: min {min(sizes)}, median {statistics.median(sizes):.0f}, "
          f"max {max(sizes)}, total {sum(sizes):,}")
    for w in warnings:
        print(f"  warning: {w}")
