"""Read a reader's own ebook (EPUB or plain text) into sections, and write the chosen ones as source.txt.

An EPUB's table of contents says where each section starts: a chapter file, or an anchor inside one. Text
before the first entry, and files no entry points into, join the section before them (books often split a
long chapter over several files). With no table of contents, headings mark the sections.

A plain-text file is split at chapter headings ("Chapter 12", "CHAPTER XII.", "XII."); with none, into
parts of about PART_WORDS words. Project Gutenberg's header and licence are cut off.

Each section is marked as story or not. Contents pages, copyright, introductions (they often give the plot
away), notes, licences and very short sections are left out by default; the reader confirms the list.

source.txt is written in the layout split.py reads: "Chapter N." on its own line, the chapter's title, then
its paragraphs, so every later stage works on an added book exactly as on a fetched one.
"""

import posixpath
import re
import unicodedata
import zipfile
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from bookpal.ingest.split import HEADING_RE, join_lines, word_count

MIN_STORY_WORDS = 150   # shorter sections are probably a title page, a part heading or a contents entry
PART_WORDS = 4000       # a text with no chapter headings is cut into parts of about this many words
MAX_FILE_BYTES = 100_000_000

NOT_STORY_RE = re.compile(
    r"\b(contents|copyright|dedication|introduction|preface|foreword|acknowledg\w*|about the (author|book|editor)"
    r"|also by|other (books|titles|works) by|by the same author|praise for|notes?|endnotes|footnotes|glossary"
    r"|index|bibliography|further reading|title ?page|half.?title|cover|frontispiece|colophon|imprint"
    r"|licen[cs]e|gutenberg|uncopyright|illustrations|list of|reading group|discussion questions"
    r"|a note on the text|chronology|appendix)\b", re.I)
NUMBER_WORDS = ("one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen"
                "|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred")
NUMBER = rf"(\d+|[IVXLCDM]+|(({NUMBER_WORDS})[- ]?)+)"
GUTENBERG_START_RE = re.compile(r"\*\*\*\s*START OF (THE|THIS) PROJECT GUTENBERG", re.I)
GUTENBERG_END_RE = re.compile(r"\*\*\*\s*END OF (THE|THIS) PROJECT GUTENBERG", re.I)


@dataclass
class Section:
    title: str
    paragraphs: list[str]
    story: bool = True
    reason: str | None = None   # why it is left out by default

    @property
    def words(self) -> int:
        return sum(word_count(p) for p in self.paragraphs)


@dataclass
class Imported:
    title: str | None
    author: str | None
    sections: list[Section] = field(default_factory=list)


class BookFileError(ValueError):
    """The file cannot be read as a book: the message says why, in the reader's words."""


# ---------------------------------------------------------------- choosing

CHAPTERISH_RE = re.compile(rf"\bchapter\b|^\s*([IVXLCDM]+|\d+)\b[.:]?(\s|$)|\b(book|part)\s+{NUMBER}\b", re.I)
OPENING_RE = re.compile(r"\b(prologue|prolog|prelude|proem|overture)\b", re.I)


def mark(sections: list[Section]) -> list[Section]:
    """Decide which sections are the story, by default."""
    for s in sections:
        text = " ".join(s.paragraphs[:3]).lower()
        if NOT_STORY_RE.search(s.title) and not CHAPTERISH_RE.search(s.title):
            s.story, s.reason = False, "front or back matter"
        elif "project gutenberg" in text or "gutenberg.org" in text:
            s.story, s.reason = False, "Project Gutenberg's notes"
        elif s.words < MIN_STORY_WORDS:
            s.story, s.reason = False, "very short"
        else:
            s.story, s.reason = True, None
    # When the chapters are numbered, what comes before the first one (an editor's preface, a contents page
    # inside the title section) is not the story, except a prologue.
    story = [s for s in sections if s.story]
    numbered = [s for s in story if CHAPTERISH_RE.search(s.title)]
    if story and len(numbered) * 2 >= len(story):
        for s in story[: story.index(numbered[0])]:
            if not OPENING_RE.search(s.title):
                s.story, s.reason = False, "before the first chapter"
    return sections


def cut_gutenberg(sections: list[Section]) -> list[Section]:
    """Split off Project Gutenberg's header (up to its START line) and licence (from its END line)."""
    out = []
    for s in sections:
        paras = s.paragraphs
        start = next((i for i, p in enumerate(paras) if GUTENBERG_START_RE.search(p)), None)
        if start is not None:
            out.append(Section("Project Gutenberg header", paras[: start + 1]))
            paras = paras[start + 1 :]
        end = next((i for i, p in enumerate(paras) if GUTENBERG_END_RE.search(p)), None)
        if end is not None:
            if paras[:end]:
                out.append(Section(s.title, paras[:end]))
            out.append(Section("Project Gutenberg licence", paras[end:]))
        elif paras:
            out.append(Section(s.title, paras))
    return out


def clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("­", "").replace(" ", " ")
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------- EPUB

BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre", "section", "article",
          "header", "footer", "tr", "dd", "dt", "figcaption", "aside", "hr", "table", "ul", "ol", "body"}
SKIP = {"script", "style", "head", "title", "svg", "math", "nav"}
HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}


@dataclass
class Block:
    text: str
    heading: int = 0   # 1-6 for h1-h6


class XhtmlBlocks(HTMLParser):
    """The text of one XHTML file as a list of blocks, and the block index at which each id appears."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self.ids: dict[str, int] = {}
        self.buf: list[str] = []
        self.skip = 0
        self.heading = 0

    def flush(self):
        text = clean("".join(self.buf))
        self.buf = []
        if text:
            self.blocks.append(Block(text, self.heading))

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
            return
        if tag in BLOCKS:
            self.flush()
        if tag in HEADINGS:
            self.heading = HEADINGS[tag]
        if tag == "br":
            self.buf.append(" ")
        if tag == "img":
            # A drop capital drawn as a picture: its alt text is the letter ("M" of "Mr. Bennet").
            alt = (dict(attrs).get("alt") or "").strip()
            if len(alt) == 1 and alt.isalpha():
                self.buf.append(alt)
        for k, v in attrs:
            if k in ("id", "name") and v:
                self.ids.setdefault(v, len(self.blocks))

    def handle_startendtag(self, tag, attrs):
        if tag in SKIP:
            return
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if tag in BLOCKS:
            self.flush()
        if tag in HEADINGS:
            self.heading = 0

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)

    def close(self):
        super().close()
        self.flush()


def xhtml_blocks(markup: str) -> XhtmlBlocks:
    p = XhtmlBlocks()
    p.feed(markup)
    p.close()
    return p


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def resolve(base_dir: str, href: str) -> tuple[str, str | None]:
    """A link's file path inside the zip, and its fragment."""
    path, _, frag = href.partition("#")
    return posixpath.normpath(posixpath.join(base_dir, unquote(path))) if path else base_dir, (unquote(frag) or None)


def toc_entries(z: zipfile.ZipFile, opf_dir: str, manifest: dict, spine_toc: str | None) -> list[tuple[str, str | None, str]]:
    """(file, fragment, title) for every table-of-contents entry, in order, from the EPUB 3 nav or the NCX."""
    nav = next((m for m in manifest.values() if "nav" in m["properties"].split()), None)
    if nav:
        nav_path = posixpath.join(opf_dir, nav["href"])
        markup = z.read(nav_path).decode("utf-8", "replace")
        entries = parse_nav(markup, posixpath.dirname(nav_path))
        if entries:
            return entries
    ncx = manifest.get(spine_toc) if spine_toc else None
    ncx = ncx or next((m for m in manifest.values() if m["media_type"] == "application/x-dtbncx+xml"), None)
    if ncx:
        ncx_path = posixpath.join(opf_dir, ncx["href"])
        root = ElementTree.fromstring(z.read(ncx_path))
        out = []
        for point in root.iter():
            if local(point.tag) != "navPoint":
                continue
            label = next((clean("".join(t.itertext())) for t in point.iter() if local(t.tag) == "text"), "")
            src = next((c.get("src") for c in point if local(c.tag) == "content"), None)
            if src:
                out.append((*resolve(posixpath.dirname(ncx_path), src), label))
        return out
    return []


class NavLinks(HTMLParser):
    """The links inside <nav epub:type="toc">."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_toc = 0
        self.depth = 0
        self.href = None
        self.text: list[str] = []
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "nav":
            if self.in_toc:
                self.depth += 1
            elif "toc" in (a.get("epub:type") or "").split() or a.get("role") == "doc-toc":
                self.in_toc, self.depth = 1, 0
        elif tag == "a" and self.in_toc and a.get("href"):
            self.href, self.text = a["href"], []

    def handle_endtag(self, tag):
        if tag == "nav" and self.in_toc:
            if self.depth:
                self.depth -= 1
            else:
                self.in_toc = 0
        elif tag == "a" and self.href is not None:
            self.links.append((self.href, clean("".join(self.text))))
            self.href = None

    def handle_data(self, data):
        if self.href is not None:
            self.text.append(data)


def parse_nav(markup: str, base_dir: str) -> list[tuple[str, str | None, str]]:
    p = NavLinks()
    p.feed(markup)
    return [(*resolve(base_dir, href), title) for href, title in p.links]


BARE_NUMBER_RE = re.compile(rf"^((chapter|book|part|letter)\s+)?{NUMBER}[.:]?$", re.I)


def section_title(toc_title: str, leading: list[str]) -> str:
    """The TOC's title, with the chapter's own subtitle added when the TOC gives only a number ('IV' ->
    'IV: The Storm'). With no TOC title, the chapter's headings."""
    if not toc_title:
        return ": ".join(leading[:2])
    # An illustrated edition's entry can carry a caption before the chapter: "He rode a black horse. CHAPTER III."
    if (m := re.search(r"\bchapter\s*[IVXLCDM\d]+\b.*$", toc_title, re.I)) and m.start() > 0:
        toc_title = m.group(0)
    if BARE_NUMBER_RE.match(toc_title) and len(toc_title.split()) <= 2:
        rest = [h for h in leading if clean(h).lower() != toc_title.lower() and not BARE_NUMBER_RE.match(h)
                and not re.search(r"\bchapter\b", h, re.I)]
        if rest:
            return f"{toc_title}: {rest[0]}"
    return toc_title


def read_epub(path: Path) -> Imported:
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise BookFileError("This file is not a valid EPUB (it is not a zip archive).") from None
    with z:
        names = set(z.namelist())
        if "META-INF/encryption.xml" in names:
            enc = z.read("META-INF/encryption.xml").decode("utf-8", "replace")
            # Fonts are often obfuscated in DRM-free books; anything else encrypted means DRM.
            encrypted = re.findall(r'URI="([^"]+)"', enc)
            if any(not re.search(r"\.(otf|ttf|woff2?)$", u, re.I) for u in encrypted):
                raise BookFileError("This EPUB is protected by DRM, so its text cannot be read. BookPal needs a "
                                   "DRM-free book, such as one from Project Gutenberg or Standard Ebooks.")
        try:
            container = ElementTree.fromstring(z.read("META-INF/container.xml"))
            opf_path = next(e.get("full-path") for e in container.iter() if local(e.tag) == "rootfile")
            opf = ElementTree.fromstring(z.read(opf_path))
        except (KeyError, StopIteration, ElementTree.ParseError):
            raise BookFileError("This EPUB is damaged: its package file is missing or unreadable.") from None
        opf_dir = posixpath.dirname(opf_path)

        title = author = None
        for e in opf.iter():
            if local(e.tag) == "title" and title is None and (e.text or "").strip():
                title = clean(e.text)
            elif local(e.tag) == "creator" and author is None and (e.text or "").strip():
                author = clean(e.text)

        manifest, spine, spine_toc = {}, [], None
        for e in opf.iter():
            if local(e.tag) == "item":
                manifest[e.get("id")] = {"href": unquote(e.get("href", "")), "media_type": e.get("media-type", ""),
                                         "properties": e.get("properties", "")}
            elif local(e.tag) == "spine":
                spine_toc = e.get("toc")
            elif local(e.tag) == "itemref" and e.get("linear", "yes") != "no":
                spine.append(e.get("idref"))
        files = [posixpath.normpath(posixpath.join(opf_dir, manifest[i]["href"])) for i in spine
                 if i in manifest and "html" in manifest[i]["media_type"]]
        if not files:
            raise BookFileError("This EPUB has no readable chapters.")

        docs = {}
        for f in files:
            try:
                docs[f] = xhtml_blocks(z.read(f).decode("utf-8", "replace"))
            except KeyError:
                continue
        entries = [e for e in toc_entries(z, opf_dir, manifest, spine_toc) if e[0] in docs]

    # Where each section starts: (file index, block index, title). Several entries at the same place
    # (a part and its first chapter) keep the last one, the most specific.
    position = {f: i for i, f in enumerate(files) if f in docs}
    starts: dict[tuple[int, int], str] = {}
    if entries:
        for f, frag, t in entries:
            at = (position[f], docs[f].ids.get(frag, 0) if frag else 0)
            starts[at] = t
    else:
        # No table of contents: the highest heading level that occurs more than once marks sections.
        levels = [b.heading for d in docs.values() for b in d.blocks if b.heading]
        top = next((lv for lv in range(1, 7) if levels.count(lv) > 1), None)
        for f, d in docs.items():
            hits = [i for i, b in enumerate(d.blocks) if top and b.heading == top]
            for i in hits or [0]:
                starts[(position[f], i)] = ""

    stream = [(position[f], i, b) for f in files if f in docs for i, b in enumerate(docs[f].blocks)]
    sections: list[tuple[str, list[Block]]] = [("Front matter", [])]
    for fi, bi, b in stream:
        if (fi, bi) in starts:
            sections.append((starts[(fi, bi)], []))
        sections[-1][1].append(b)

    out = []
    for toc_title, blocks in sections:
        leading = []
        while blocks and blocks[0].heading:
            leading.append(blocks.pop(0).text)
        paras = [b.text for b in blocks]
        name = section_title(toc_title, leading) or (paras[0][:60] if paras else "")
        if paras:
            out.append(Section(name or "Untitled", paras))
    if not out:
        raise BookFileError("No text was found in this EPUB.")
    return Imported(title, author, mark(cut_gutenberg(out)))


# ---------------------------------------------------------------- plain text

TXT_HEADINGS = [
    re.compile(rf"^chapter\s+{NUMBER}\b[.:]?(\s+.*)?$", re.I),
    re.compile(rf"^letter\s+{NUMBER}\b[.:]?(\s+.*)?$", re.I),
    re.compile(r"^[IVXLCDM]+\.?$|^[IVXLCDM]+\.\s+[A-Z].*$"),   # "XII." or "XII. The Storm", never "I went"
    re.compile(r"^\d{1,3}\.?$"),
]


def decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def is_heading(pattern: re.Pattern, para: str) -> bool:
    return len(para.split()) <= 12 and bool(pattern.match(para)) and not para.endswith(",")


def looks_like_subtitle(para: str) -> bool:
    """A chapter title on the line after "Chapter 3": short, and not ending like a sentence or a speech."""
    if len(para.split()) > 12:
        return False
    return para.isupper() or not re.search(r"[.!?,;:\"”’']$", para.rstrip(")]"))


def read_txt(path: Path) -> Imported:
    text = decode(path.read_bytes()).replace("\r\n", "\n").replace("\r", "\n")
    head = text[:5000]
    title = (m.group(1).strip() if (m := re.search(r"^Title:\s*(.+)$", head, re.M)) else None)
    author = (m.group(1).strip() if (m := re.search(r"^Author:\s*(.+)$", head, re.M)) else None)
    paras = [clean(join_lines(b)) for b in re.split(r"\n\s*\n", text)]
    paras = [p for p in paras if p]
    if not paras:
        raise BookFileError("The file is empty.")

    # The heading pattern that finds the most sections with text between them.
    best, best_hits, best_real = None, [], 1
    for pattern in TXT_HEADINGS:
        hits = [i for i, p in enumerate(paras) if is_heading(pattern, p)]
        real = sum(1 for a, b in zip(hits, hits[1:] + [len(paras)]) if b - a > 3)
        if real > best_real:
            best, best_hits, best_real = pattern, hits, real
    sections: list[Section] = []
    if best:
        first = Section("Front matter", paras[: best_hits[0]])
        if first.paragraphs:
            sections.append(first)
        for k, i in enumerate(best_hits):
            end = best_hits[k + 1] if k + 1 < len(best_hits) else len(paras)
            name, body = paras[i], paras[i + 1 : end]
            if body and len(body) > 1 and looks_like_subtitle(body[0]) and not best.match(body[0]):
                name, body = f"{name.rstrip('.:')}: {body[0]}", body[1:]
            sections.append(Section(name.rstrip("."), body))
    else:
        start = next((i + 1 for i, p in enumerate(paras) if GUTENBERG_START_RE.search(p)), 0)
        if start:
            sections.append(Section("Project Gutenberg header", paras[:start]))
        part, size = [], 0
        for p in paras[start:]:
            part.append(p)
            size += word_count(p)
            if size >= PART_WORDS:
                sections.append(Section(f"Part {sum(s.title.startswith('Part ') for s in sections) + 1}", part))
                part, size = [], 0
        if part:
            sections.append(Section(f"Part {sum(s.title.startswith('Part ') for s in sections) + 1}", part))
    return Imported(title, author, mark(cut_gutenberg([s for s in sections if s.paragraphs])))


# ---------------------------------------------------------------- entry points

def read(path: Path) -> Imported:
    path = Path(path)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise BookFileError(f"The file is larger than {MAX_FILE_BYTES // 1_000_000} MB.")
    suffix = path.suffix.lower()
    if suffix == ".epub":
        return read_epub(path)
    if suffix in (".txt", ".text", ""):
        return read_txt(path)
    if suffix in (".mobi", ".azw", ".azw3", ".kfx", ".pdf"):
        raise BookFileError(f"BookPal reads EPUB and plain-text files, not {suffix[1:].upper()}. Calibre "
                           "(https://calibre-ebook.com) can convert a DRM-free book to EPUB.")
    raise BookFileError(f"BookPal reads EPUB (.epub) and plain-text (.txt) files, not {suffix or 'this kind of'} files.")


ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}


def number_value(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    t = token.lower()
    if t and all(c in ROMAN for c in t):
        total = 0
        for a, b in zip(t, t[1:] + " "):
            total += -ROMAN[a] if b != " " and ROMAN[a] < ROMAN[b] else ROMAN[a]
        return total
    return None


def chapter_title(n: int, title: str) -> str:
    """The title the viewer shows after "Chapter n: ". The book's own "Chapter 4: The Storm" (or "IV. The Storm")
    becomes "The Storm" when its number is n; a different number (a book with a prologue) is kept."""
    title = clean(title)
    m = re.match(r"^(chapter\s+)?(\d+|[IVXLCDM]+)\s*[.:]\s+(\S.*)$", title, re.I) \
        or re.match(r"^(chapter\s+)(\d+|[IVXLCDM]+)\s+(\S.*)$", title, re.I)
    if m and number_value(m.group(2)) == n:
        return m.group(3)
    return title or f"Chapter {n}"


def compose(sections: list[Section]) -> str:
    """source.txt from the story sections, in split.py's layout."""
    story = [s for s in sections if s.story]
    if not story:
        raise BookFileError("No sections were chosen as the story.")
    chapters = []
    for n, s in enumerate(story, 1):
        title = chapter_title(n, s.title)
        # A paragraph that reads exactly like split.py's chapter line is a stray heading: leave it out.
        body = [clean(p) for p in s.paragraphs if not HEADING_RE.match(clean(p))]
        chapters.append(f"Chapter {n}.\n\n{title}\n\n" + "\n\n".join(p for p in body if p))
    return "\n\n\n".join(chapters) + "\n"


def to_json(sections: list[Section]) -> list[dict]:
    return [{**asdict(s), "words": s.words} for s in sections]


def from_json(rows: list[dict]) -> list[Section]:
    return [Section(r["title"], r["paragraphs"], r["story"], r.get("reason")) for r in rows]
