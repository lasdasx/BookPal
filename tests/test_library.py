"""Adding a reader's own book: the importer (EPUB and text), choosing the story, the build runner, and the
library endpoints of `bookpal serve`. No model is called: the stages are replaced where a test runs a build."""

import json
import os
import threading
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from bookpal import pipeline, serve
from bookpal.books import all_books, get_book, new_slug
from bookpal.ingest import importer, split
from bookpal.ingest.importer import BookFileError, Section

WORDS = "The rain came down on the old house while the clock in the hall struck the hour again. "  # 18 words


def body(n_sentences: int, start: str = "") -> str:
    return start + WORDS * n_sentences


# ---------------------------------------------------------------- building test EPUBs

CONTAINER = """<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""


def xhtml(inner: str) -> str:
    return (f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
            f'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>x</title><style>p {{}}</style></head>'
            f"<body>{inner}</body></html>")


def make_epub(path: Path, files: dict[str, str], nav: list[tuple[str, str]] | None = None,
              ncx: list[tuple[str, str]] | None = None, extra: dict[str, str] | None = None) -> Path:
    """An EPUB whose spine is `files` in order; `nav` and `ncx` are (href, title) table-of-contents entries."""
    items = "".join(f'<item id="f{i}" href="{name}" media-type="application/xhtml+xml"/>' for i, name in enumerate(files))
    spine = "".join(f'<itemref idref="f{i}"/>' for i in range(len(files)))
    if nav is not None:
        items += '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    if ncx is not None:
        items += '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
    opf = (f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
           f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>The Test Novel</dc:title>'
           f'<dc:creator>Ann Author</dc:creator></metadata><manifest>{items}</manifest>'
           f"<spine{' toc=\"ncx\"' if ncx is not None else ''}>"
           f"{spine}</spine></package>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", opf)
        for name, inner in files.items():
            z.writestr(f"OEBPS/{name}", xhtml(inner))
        if nav is not None:
            links = "".join(f'<li><a href="{h}">{t}</a></li>' for h, t in nav)
            z.writestr("OEBPS/nav.xhtml", xhtml(f'<nav epub:type="toc"><ol>{links}</ol></nav>'))
        if ncx is not None:
            points = "".join(f'<navPoint id="p{i}"><navLabel><text>{t}</text></navLabel><content src="{h}"/></navPoint>'
                             for i, (h, t) in enumerate(ncx))
            z.writestr("OEBPS/toc.ncx", f'<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/">'
                                        f"<navMap>{points}</navMap></ncx>")
        for name, text in (extra or {}).items():
            z.writestr(name, text)
    return path


def novel_files() -> dict[str, str]:
    return {
        "title.xhtml": "<h1>The Test Novel</h1><p>Ann Author</p>",
        "intro.xhtml": f"<h2>Introduction</h2><p>{body(20, 'In this novel the butler did it. ')}</p>",
        "ch1.xhtml": f'<h2>Chapter 1</h2><h3>The Storm</h3><p><img alt="T" src="t.png"/>{body(10, "he storm began. ")[0:]}</p>'
                     f"<p>{body(10)}</p>",
        # Two chapters in one file, each starting at an anchor.
        "ch2.xhtml": f'<h2 id="c2">Chapter 2: The Calm</h2><p>{body(12, "Morning came. ")}</p>'
                     f'<div id="c3"><h2>Chapter 3</h2></div><p>{body(6, "Night fell. ")}</p>',
        # The rest of chapter 3, in a file of its own with no table-of-contents entry.
        "ch3b.xhtml": f"<p>{body(6, 'Still night. ')}</p><p>THE END</p>",
    }


NOVEL_TOC = [("title.xhtml", "Title Page"), ("intro.xhtml", "Introduction"), ("ch1.xhtml", "1"),
             ("ch2.xhtml#c2", "Chapter 2: The Calm"), ("ch2.xhtml#c3", "Chapter 3")]


# ---------------------------------------------------------------- the importer

def test_an_epub_is_split_at_its_table_of_contents(tmp_path):
    got = importer.read(make_epub(tmp_path / "novel.epub", novel_files(), nav=NOVEL_TOC))
    assert (got.title, got.author) == ("The Test Novel", "Ann Author")
    assert [(s.title, s.story, s.reason) for s in got.sections] == [
        ("Title Page", False, "front or back matter"),
        ("Introduction", False, "front or back matter"),   # introductions give the plot away
        ("1: The Storm", True, None),                       # the TOC's bare number gets the chapter's subtitle
        ("Chapter 2: The Calm", True, None),
        ("Chapter 3", True, None),
    ]
    ch1, ch2, ch3 = got.sections[2:]
    assert ch1.paragraphs[0].startswith("The storm began.")  # the drop capital's alt text is kept
    assert ch2.paragraphs[0].startswith("Morning came.") and len(ch2.paragraphs) == 1
    assert [p[:11] for p in ch3.paragraphs] == ["Night fell.", "Still night", "THE END"]  # the next file joins it
    assert all("Chapter" not in p for s in got.sections for p in s.paragraphs)  # headings are not text


def test_an_epub2_uses_its_ncx(tmp_path):
    got = importer.read(make_epub(tmp_path / "old.epub", novel_files(), ncx=NOVEL_TOC))
    assert [s.title for s in got.sections if s.story] == ["1: The Storm", "Chapter 2: The Calm", "Chapter 3"]


def test_an_epub_without_a_table_of_contents_splits_at_headings(tmp_path):
    files = {f"c{i}.xhtml": f"<h2>Part {i}</h2><p>{body(12)}</p>" for i in range(1, 4)}
    got = importer.read(make_epub(tmp_path / "bare.epub", files))
    assert [s.title for s in got.sections] == ["Part 1", "Part 2", "Part 3"]


def test_a_drm_epub_is_refused_but_obfuscated_fonts_are_fine(tmp_path):
    enc = '<encryption><EncryptedData><CipherData><CipherReference URI="{}"/></CipherData></EncryptedData></encryption>'
    locked = make_epub(tmp_path / "drm.epub", novel_files(), nav=NOVEL_TOC,
                       extra={"META-INF/encryption.xml": enc.format("OEBPS/ch1.xhtml")})
    with pytest.raises(BookFileError, match="DRM"):
        importer.read(locked)
    fonts = make_epub(tmp_path / "fonts.epub", novel_files(), nav=NOVEL_TOC,
                      extra={"META-INF/encryption.xml": enc.format("OEBPS/fonts/a.otf")})
    assert len(importer.read(fonts).sections) == 5


@pytest.mark.parametrize("name, data, message", [
    ("broken.epub", b"not a zip", "not a valid EPUB"),
    ("book.mobi", b"x", "Calibre"),
    ("book.pdf", b"x", "not PDF"),
    ("book.docx", b"x", "not .docx"),
])
def test_files_that_cannot_be_read_say_why(tmp_path, name, data, message):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(BookFileError, match=message):
        importer.read(tmp_path / name)


GUTENBERG_TXT = """The Project Gutenberg eBook of A Plain Tale

Title: A Plain Tale

Author: Bea Writer

*** START OF THE PROJECT GUTENBERG EBOOK A PLAIN TALE ***

A PLAIN TALE

Contents

I. The Start
II. The Middle

I.

The Start

{one}

I went home, and the rain kept falling.

{one}

II.

The Middle

{two}

{two}

*** END OF THE PROJECT GUTENBERG EBOOK A PLAIN TALE ***

The licence text, with the Project Gutenberg name in it.
"""


def test_a_text_file_is_split_at_its_chapter_headings(tmp_path):
    f = tmp_path / "tale.txt"
    f.write_text(GUTENBERG_TXT.format(one=body(5), two=body(6)), encoding="utf-8")
    got = importer.read(f)
    assert (got.title, got.author) == ("A Plain Tale", "Bea Writer")
    story = [s for s in got.sections if s.story]
    assert [s.title for s in story] == ["I: The Start", "II: The Middle"]
    # "I went home" is a sentence, not a chapter heading.
    assert "I went home, and the rain kept falling." in story[0].paragraphs
    assert not any("Gutenberg" in p for s in story for p in s.paragraphs)
    assert {s.title for s in got.sections if not s.story} >= {"Project Gutenberg header", "Project Gutenberg licence"}


def test_a_text_file_without_headings_is_cut_into_parts(tmp_path):
    f = tmp_path / "flat.txt"
    f.write_text("\n\n".join(body(10) for _ in range(60)), encoding="cp1252")
    got = importer.read(f)
    assert [s.title for s in got.sections] == ["Part 1", "Part 2", "Part 3"]
    assert sum(s.words for s in got.sections) == 60 * 10 * 18


def test_the_story_starts_at_the_first_numbered_chapter_but_keeps_a_prologue():
    sections = [Section("The Novel", [body(20, "CONTENTS ")]), Section("Prologue", [body(20)]),
                Section("I. Introduction", [body(20)]),   # a chapter called Introduction is still a chapter
                Section("II. The Road", [body(20)]), Section("Notes", [body(20)]), Section("III.", [body(2)])]
    importer.mark(sections)
    assert [(s.story, s.reason) for s in sections] == [
        (False, "before the first chapter"), (True, None), (True, None), (True, None),
        (False, "front or back matter"), (False, "very short")]


@pytest.mark.parametrize("n, title, shown", [
    (1, "Chapter 1. Mr. Sherlock Holmes", "Mr. Sherlock Holmes"),
    (4, "IV: The Storm", "The Storm"),
    (4, "CHAPTER IV. The Storm", "The Storm"),
    (2, "Chapter 1. Loomings", "Chapter 1. Loomings"),   # the book's own number differs (a prologue came first)
    (3, "Chapter 3", "Chapter 3"),
    (5, "Epilogue", "Epilogue"),
])
def test_chapter_titles_drop_a_number_that_matches(n, title, shown):
    assert importer.chapter_title(n, title) == shown


def test_the_composed_source_splits_into_the_chosen_chapters(tmp_path):
    got = importer.read(make_epub(tmp_path / "novel.epub", novel_files(), nav=NOVEL_TOC))
    chapters, paragraphs, passages, contents = split.build(importer.compose(got.sections))
    assert [(c.n, c.title) for c in chapters] == [(1, "The Storm"), (2, "The Calm"), (3, "Chapter 3")]
    assert split.check(chapters, paragraphs, passages, contents) is not None
    text = " ".join(p.text for p in passages)
    assert "butler did it" not in text and "THE END" not in text  # no introduction; the end mark is dropped
    assert text.split() == " ".join(p for s in got.sections if s.story for p in s.paragraphs
                                    if p != "THE END").split()


def test_composing_with_no_story_is_refused():
    with pytest.raises(BookFileError):
        importer.compose([Section("Notes", ["x"], story=False)])


# ---------------------------------------------------------------- books, add and choose

def test_books_are_found_by_folder(tmp_path):
    assert get_book("hound").gutenberg_id == 2852 and get_book("hound").verify_model == "sonnet"
    assert all_books(tmp_path) == []
    with pytest.raises(SystemExit, match="Unknown book"):
        get_book("../hound")
    (tmp_path / "time-machine").mkdir()
    assert new_slug("The Time Machine", tmp_path) == "time-machine-2"
    assert new_slug("¿?", tmp_path) == "book"


def test_add_then_choose_writes_the_source(tmp_path):
    epub = make_epub(tmp_path / "novel.epub", novel_files(), nav=NOVEL_TOC)
    root = tmp_path / "books"
    root.mkdir()
    book = pipeline.add(epub, root=root)
    assert book.slug == "test-novel" and book.added and book.extract_model == book.verify_model == "haiku"
    assert (book.dir / ".gitignore").read_text().strip().endswith("*")       # the book's text stays out of git
    assert (book.dir / "raw" / "original.epub").read_bytes() == epub.read_bytes()
    assert [b.slug for b in all_books(root)] == ["test-novel"]
    assert pipeline.read_status(book)["state"] == "choosing"
    rows = pipeline.section_rows(book)
    assert [r["story"] for r in rows] == [False, False, True, True, True] and "paragraphs" not in rows[0]

    book = pipeline.choose(book, [2, 4], title="A Better Title")
    assert get_book("test-novel", root).title == "A Better Title"
    chapters, *_ = split.build(book.source_path.read_text())
    assert [c.title for c in chapters] == ["The Storm", "Chapter 3"]
    assert [r["story"] for r in pipeline.section_rows(book)] == [False, False, True, False, True]
    with pytest.raises(ValueError, match="no section 9"):
        pipeline.choose(book, [9])

    pipeline.remove(book)
    assert not book.dir.exists()
    with pytest.raises(ValueError, match="came with BookPal"):
        pipeline.remove(get_book("hound"))


def test_parse_indices():
    assert pipeline.parse_indices("3-5, 9,4") == [3, 4, 5, 9]


# ---------------------------------------------------------------- the build runner

@pytest.fixture
def added(tmp_path, monkeypatch):
    root = tmp_path / "books"
    root.mkdir()
    book = pipeline.choose(pipeline.add(make_epub(tmp_path / "n.epub", novel_files(), nav=NOVEL_TOC), root=root))
    monkeypatch.setattr(pipeline, "preflight", lambda calls=True, backend=None: None)
    return book


def test_a_build_runs_every_stage_and_records_where_it_is(added, monkeypatch):
    seen = []

    def stage(book, name, calls, step, backend):
        assert backend == "claude"
        seen.append((name, pipeline.read_status(book)["state"]))
        if name == "extract":
            step(2, 3)
            assert pipeline.read_status(book)["step"] == 2

    monkeypatch.setattr(pipeline, "run_stage", stage)
    pipeline.build(added, log=lambda *_: None)
    assert seen == [(s, "building") for s in pipeline.STAGES]
    s = pipeline.read_status(added)
    assert s["state"] == "ready" and pipeline.progress(s) == 1.0


def test_a_failed_build_says_why_and_resumes(added, monkeypatch):
    def stage(book, name, calls, step, backend):
        if name == "verify":
            raise RuntimeError("claude -p failed (1): Claude AI usage limit reached")

    monkeypatch.setattr(pipeline, "run_stage", stage)
    with pytest.raises(RuntimeError):
        pipeline.build(added, log=lambda *_: None)
    s = pipeline.summary(added)
    assert (s["state"], s["stage"]) == ("failed", "verify") and "usage limit" in s["error"]
    assert 0.6 < s["progress"] < 0.7   # split, embed and extract are done

    monkeypatch.setattr(pipeline, "run_stage", lambda *a: None)
    pipeline.build(added, log=lambda *_: None)
    assert pipeline.read_status(added)["state"] == "ready"


def test_a_build_whose_process_died_is_stopped(added):
    pipeline.write_status(added, state="building", stage="extract", pid=2**22 + 12345)
    assert pipeline.read_status(added)["state"] == "stopped"
    pipeline.write_status(added, state="building", stage="extract", pid=os.getpid())
    assert pipeline.read_status(added)["state"] == "building"
    # Another live process holds the book: a second build is refused.
    pipeline.write_status(added, state="building", stage="extract", pid=os.getppid())
    with pytest.raises(SystemExit, match="already being built"):
        pipeline.build(added, log=lambda *_: None)


def test_a_build_can_run_on_openrouter(added, monkeypatch):
    seen = set()
    monkeypatch.setattr(pipeline, "run_stage", lambda book, name, calls, step, backend: seen.add(backend))
    pipeline.build(added, log=lambda *_: None, backend="openrouter")
    assert seen == {"openrouter"}


def test_a_build_on_openrouter_needs_a_key(monkeypatch, tmp_path):
    from bookpal.graph import load

    monkeypatch.setattr(load, "RELATE_BIN", Path(__file__))   # any file that exists
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert "OPENROUTER_API_KEY" in pipeline.preflight(backend="openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    assert pipeline.preflight(backend="openrouter") is None


def test_preflight_needs_the_relate_binary(monkeypatch, tmp_path):
    from bookpal.graph import load

    monkeypatch.setattr(load, "RELATE_BIN", tmp_path / "missing")
    assert "relate" in pipeline.preflight(calls=False)


# ---------------------------------------------------------------- the library endpoints

@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "books"
    root.mkdir()
    started = []
    jobs = serve.Jobs(root)
    monkeypatch.setattr(jobs, "start", lambda book, backend="claude": (started.append(book.slug),
                                                     pipeline.write_status(book, state="building", stage="split",
                                                                           pid=os.getpid())))
    monkeypatch.setattr(serve.agent, "claude_problem", lambda: None)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler("haiku", serve.Graphs(), jobs, root))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", root, started
    httpd.shutdown()
    httpd.server_close()


def call(url, path, body=None, headers=None, data=None):
    hdrs = {"X-BookPal": "1", **(headers or {})}
    if body is not None:
        data, hdrs["Content-Type"] = json.dumps(body).encode(), "application/json"
    req = urllib.request.Request(url + path, data=data, headers=hdrs, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.load(res)


def test_upload_choose_and_build(library, tmp_path):
    url, root, started = library
    assert call(url, "/api/books")["books"] == []
    epub = make_epub(tmp_path / "My Novel.epub", novel_files(), nav=NOVEL_TOC)
    added = call(url, "/api/books", data=epub.read_bytes(), headers={"X-Filename": "My%20Novel.epub"})
    assert added["slug"] == "test-novel" and added["state"] == "choosing"
    assert [s["story"] for s in added["sections"]] == [False, False, True, True, True]

    with pytest.raises(urllib.error.HTTPError) as e:   # not built: no graph for the viewer
        call(url, "/books/test-novel/graph.json")
    assert e.value.code == 404

    out = call(url, "/api/books/test-novel/build", {"story": [2, 3], "author": "A. Author"})
    assert started == ["test-novel"] and out["state"] == "building" and out["author"] == "A. Author"
    assert "Chapter 2." in (root / "test-novel" / "source.txt").read_text()
    with pytest.raises(urllib.error.HTTPError) as e:   # already building
        call(url, "/api/books/test-novel/build", {})
    assert e.value.code == 400

    pipeline.write_status(get_book("test-novel", root), state="failed", stage="verify", error="x")
    assert call(url, "/api/books/test-novel/remove", {}) == {"removed": "test-novel"}
    assert call(url, "/api/books")["books"] == []


@pytest.mark.parametrize("path, body", [("/api/books/test-novel/build", {"story": "all"}),
                                        ("/api/books/test-novel/build", {"story": [99]})])
def test_bad_build_requests_are_refused(library, tmp_path, path, body):
    url, _, started = library
    epub = make_epub(tmp_path / "n.epub", novel_files(), nav=NOVEL_TOC)
    call(url, "/api/books", data=epub.read_bytes(), headers={"X-Filename": "n.epub"})
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url, path, body)
    assert e.value.code == 400 and started == []


def test_an_unreadable_upload_is_refused_and_leaves_nothing(library):
    url, root, _ = library
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url, "/api/books", data=b"not a zip", headers={"X-Filename": "x.epub"})
    assert e.value.code == 400 and "not a valid EPUB" in json.load(e.value)["error"]
    assert list(root.iterdir()) == []


def test_library_posts_need_the_header(library, tmp_path):
    url, root, _ = library
    epub = make_epub(tmp_path / "n.epub", novel_files(), nav=NOVEL_TOC)
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(urllib.request.Request(url + "/api/books", data=epub.read_bytes(), method="POST",
                                                      headers={"X-Filename": "n.epub"}))
    assert e.value.code == 403 and list(root.iterdir()) == []


def test_the_viewer_gets_a_built_books_graph(tmp_path):
    """Hound has no status.json: a book built before the library existed counts as ready."""
    hound = get_book("hound")
    assert pipeline.read_status(hound)["state"] == "ready" or hound.status_path.exists()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler("haiku", serve.Graphs(), serve.Jobs()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{httpd.server_address[1]}"
        with urllib.request.urlopen(url + "/books/hound/graph.json") as res:
            assert res.read() == (hound.dir / "graph.json").read_bytes()
        for bad in ("/books/..%2Fbooks%2Fhound/graph.json", "/books/nope/graph.json"):
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(url + bad)
        # Only graph.json is served from a book's folder: anything else gets the viewer's page.
        if (serve.DIST / "index.html").exists():
            with urllib.request.urlopen(url + "/books/hound/book.rl") as res:
                assert res.read() == (serve.DIST / "index.html").read_bytes()
    finally:
        httpd.shutdown()
        httpd.server_close()
