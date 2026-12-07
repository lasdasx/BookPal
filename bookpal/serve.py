"""`bookpal serve`: the library, the viewer and its chat, on this computer only.

  GET  /                          the built viewer (viewer/dist; built first if missing or older than its sources).
                                  /?book=<slug> opens a book; no book: the library
  GET  /books/<slug>/graph.json   the book's graph, for the viewer (only once the book is built)
  GET  /api/books                 {books: [summary], building, model, problem}: the library
  GET  /api/books/<slug>          a book's summary, with its sections when it was added from a file
  POST /api/books                 upload a book: the file is the body, its name in X-Filename (URL-encoded)
                                  -> the new book's summary and sections, waiting to be confirmed
  POST /api/books/<slug>/build    {story: [section indexes], title, author} (all optional): start or resume
                                  the build, as a child process running `bookpal build <slug>`; one at a time
  POST /api/books/<slug>/stop     stop the build (it resumes from where it stopped)
  POST /api/books/<slug>/remove   delete a book the reader added
  GET  /api/info?book=<slug>      {book, title, model, problem}: problem says why the chat cannot run (no
                                  claude, not signed in), or is null
  POST /api/chat                  {book, bookmark, question, history} -> a stream of JSON lines:
                                    {"type": "tool", "id", "name"}       a lookup started
                                    {"type": "tool_done", "id", "ok"}    it returned
                                    {"type": "text", "text"}             the next checked sentence(s) of the answer
                                    {"type": "text_reset"}               clear the streamed text
                                    {"type": "answer", ...}              agent.finish's result
                                    {"type": "withheld"}                 the answer cited past the bookmark
                                    {"type": "error", "message"}

Every POST must carry the header X-BookPal: 1, and every request must be addressed to localhost: a web page
from another site can do neither, so it cannot start builds, delete books or spend the reader's Claude plan.

The server does the model's work only. Every graph query the page shows runs in the browser (Relate's
WebAssembly build), and every one the model makes runs in the MCP server `claude -p` starts. The server opens
a book's book.rl itself only to check each answer, on that book's own thread (a Relate connection is tied to
its thread).
"""

import json
import mimetypes
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from bookpal import agent, pipeline
from bookpal.books import BOOKS_DIR, REPO_ROOT, SLUG_RE, Book, all_books, get_book
from bookpal.ingest.importer import MAX_FILE_BYTES, BookFileError
from bookpal.query import Graph, SpoilerError

VIEWER = REPO_ROOT / "viewer"
DIST = VIEWER / "dist"
SOURCES = [VIEWER / "src", VIEWER / "index.html", VIEWER / "package.json", VIEWER / "vite.config.js",
           REPO_ROOT / "bookpal" / "queries.cypher"]
MAX_BODY = 200_000
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


def newest(paths: list[Path]) -> float:
    times = []
    for p in paths:
        if p.is_dir():
            times += [f.stat().st_mtime for f in p.rglob("*") if f.is_file()]
        elif p.exists():
            times.append(p.stat().st_mtime)
    return max(times, default=0)


def build_viewer(force: bool = False) -> None:
    index = DIST / "index.html"
    if not force and index.exists() and index.stat().st_mtime >= newest(SOURCES):
        return
    if not shutil.which("npm"):
        if index.exists():
            print("Node.js is not installed, so the viewer cannot be rebuilt: serving the last build.", flush=True)
            return
        raise SystemExit("The viewer needs building once, which needs Node.js 20 or later (https://nodejs.org). "
                         "Install it and run `bookpal serve` again.")
    if not (VIEWER / "node_modules").exists():
        print("Installing the viewer's packages (npm install)…", flush=True)
        subprocess.run(["npm", "install"], cwd=VIEWER, check=True)
    print("Building the viewer (npm run build)…", flush=True)
    subprocess.run(["npm", "run", "build"], cwd=VIEWER, check=True)


class Graphs:
    """One open graph per book, each on its own thread. A book rebuilt since it was opened is opened again."""

    def __init__(self):
        self.lock = threading.Lock()
        self.open: dict[str, tuple[ThreadPoolExecutor, dict, float]] = {}

    def run(self, book: Book, fn):
        rl = book.dir / "book.rl"
        stamp = rl.stat().st_mtime
        with self.lock:
            entry = self.open.get(book.slug)
            if entry and entry[2] != stamp:
                entry[0].shutdown(wait=False, cancel_futures=True)
                entry = None
            if not entry:
                holder: dict = {}
                pool = ThreadPoolExecutor(1, initializer=lambda: holder.update(g=Graph(book)))
                entry = self.open[book.slug] = (pool, holder, stamp)
        pool, holder, _ = entry
        return pool.submit(lambda: fn(holder["g"])).result()

    def close(self, slug: str | None = None):
        with self.lock:
            for s in [slug] if slug else list(self.open):
                if s in self.open:
                    self.open.pop(s)[0].shutdown(wait=False, cancel_futures=True)


class Jobs:
    """Builds started from the page: one at a time, each a child process running `bookpal build <slug>`."""

    def __init__(self, root: Path = BOOKS_DIR):
        self.root = root
        self.lock = threading.Lock()
        self.procs: dict[str, subprocess.Popen] = {}

    def running(self) -> str | None:
        with self.lock:
            for slug, proc in list(self.procs.items()):
                if proc.poll() is not None:   # finished: reap it
                    del self.procs[slug]
            return next(iter(self.procs), None)

    def start(self, book: Book) -> None:
        busy = self.running()
        if busy:
            raise ValueError("Another book is being built. One book is built at a time: wait for it, or stop it.")
        if problem := pipeline.preflight():
            raise ValueError(problem)
        log = open(book.dir / "build.log", "a", encoding="utf-8")  # noqa: SIM115 - the child owns it
        proc = subprocess.Popen([sys.executable, "-m", "bookpal.cli", "build", book.slug], cwd=REPO_ROOT,
                                stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        log.close()
        with self.lock:
            self.procs[book.slug] = proc
        pipeline.write_status(book, state="building", stage="split", pid=proc.pid)

    def stop(self, slug: str) -> None:
        with self.lock:
            proc = self.procs.get(slug)
        if proc and proc.poll() is None:
            proc.send_signal(signal.SIGINT)   # the build records "Stopped." and kills its claude -p call
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()

    def stop_all(self) -> None:
        for slug in list(self.procs):
            self.stop(slug)


def book_or_none(slug: str | None, root: Path = BOOKS_DIR) -> Book | None:
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        return None
    try:
        return get_book(slug, root)
    except SystemExit:
        return None


def make_handler(model: str, graphs: Graphs, jobs: Jobs, root: Path = BOOKS_DIR):
    """`root`: the books folder (tests use their own)."""
    find = lambda slug: book_or_none(slug, root)  # noqa: E731

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # quiet: only errors
            pass

        def send_json(self, status: int, body: dict) -> None:
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def send_file(self, file: Path, cache: bool = False) -> None:
            data = file.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(file.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "max-age=31536000, immutable" if cache else "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def local(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            host = host.rsplit(":", 1)[0] if not host.endswith("]") else host
            if host not in LOCAL_HOSTS:
                self.send_json(403, {"error": "BookPal answers only requests to localhost."})
                return False
            return True

        def read_json(self) -> dict:
            size = int(self.headers.get("Content-Length", 0))
            if size > MAX_BODY:
                raise ValueError("the request is too large")
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("the request must be a JSON object")
            return body

        # ------------------------------------------------------------ GET

        def do_GET(self):
            if not self.local():
                return
            url = urlsplit(self.path)
            path, query = url.path, parse_qs(url.query)
            if path == "/api/books":
                return self.send_json(200, {"books": [pipeline.summary(b) for b in all_books(root)],
                                            "building": jobs.running(), "model": model,
                                            "problem": agent.claude_problem()})
            if m := re.fullmatch(r"/api/books/([^/]+)", path):
                book = find(m.group(1))
                if not book:
                    return self.send_json(404, {"error": "no such book"})
                jobs.running()
                out = pipeline.summary(book)
                if book.sections_path.exists():
                    out["sections"] = pipeline.section_rows(book)
                return self.send_json(200, out)
            if path == "/api/info":
                book = find((query.get("book") or [None])[0])
                if not book:
                    return self.send_json(404, {"error": "no such book"})
                return self.send_json(200, {"book": book.slug, "title": book.title, "model": model,
                                            "problem": agent.claude_problem()})
            if m := re.fullmatch(r"/books/([^/]+)/graph\.json", path):
                book = find(m.group(1))
                if not book or not book.built or pipeline.read_status(book)["state"] != "ready":
                    return self.send_json(404, {"error": "this book is not built yet"})
                return self.send_file(book.dir / "graph.json")
            file = (DIST / path.lstrip("/")).resolve()
            if not file.is_relative_to(DIST.resolve()) or not file.is_file():
                file = DIST / "index.html"
            self.send_file(file, cache="/assets/" in path)

        # ------------------------------------------------------------ POST

        def do_POST(self):
            if not self.local():
                return
            if self.headers.get("X-BookPal") != "1":
                return self.send_json(403, {"error": "missing the X-BookPal header"})
            path = urlsplit(self.path).path
            try:
                if path == "/api/chat":
                    return self.chat()
                if path == "/api/books":
                    return self.upload()
                if m := re.fullmatch(r"/api/books/([^/]+)/(build|stop|remove)", path):
                    book = find(m.group(1))
                    if not book:
                        return self.send_json(404, {"error": "no such book"})
                    return getattr(self, m.group(2))(book)
                return self.send_json(404, {"error": "not found"})
            except (ValueError, KeyError, TypeError, BookFileError) as e:
                return self.send_json(400, {"error": str(e)})

        def upload(self):
            size = int(self.headers.get("Content-Length", 0))
            if size <= 0:
                raise ValueError("the file is empty")
            if size > MAX_FILE_BYTES:
                raise ValueError(f"the file is larger than {MAX_FILE_BYTES // 1_000_000} MB")
            name = Path(unquote(self.headers.get("X-Filename") or "book.epub")).name or "book.epub"
            with tempfile.TemporaryDirectory() as tmp:
                file = Path(tmp) / name
                with open(file, "wb") as f:
                    left = size
                    while left:
                        chunk = self.rfile.read(min(left, 1 << 20))
                        if not chunk:
                            raise ValueError("the upload was cut short")
                        f.write(chunk)
                        left -= len(chunk)
                book = pipeline.add(file, root=root)
            out = pipeline.summary(book)
            out["sections"] = pipeline.section_rows(book)
            self.send_json(200, out)

        def build(self, book: Book):
            body = self.read_json()
            if book.sections_path.exists():
                story = body.get("story")
                if story is not None and (not isinstance(story, list) or not all(isinstance(i, int) for i in story)):
                    raise ValueError("story must be a list of section numbers")
                title, author = body.get("title"), body.get("author")
                if story is not None or title or author or not book.source_path.exists():
                    book = pipeline.choose(book, story, title=title if isinstance(title, str) else None,
                                           author=author if isinstance(author, str) else None)
            elif not book.source_path.exists():
                raise ValueError("this book has no text to build from")
            if pipeline.read_status(book).get("state") == "building":
                raise ValueError("this book is already being built")
            jobs.start(book)
            self.send_json(200, pipeline.summary(book))

        def stop(self, book: Book):
            jobs.stop(book.slug)
            self.send_json(200, pipeline.summary(book))

        def remove(self, book: Book):
            graphs.close(book.slug)
            pipeline.remove(book)
            self.send_json(200, {"removed": book.slug})

        def chat(self):
            body = self.read_json()
            book = find(body.get("book"))
            if not book or not book.built:
                raise ValueError("no such book, or it is not built yet")
            last_passage = graphs.run(book, lambda g: g.last_passage)
            bookmark, question = body["bookmark"], body["question"]
            history = body.get("history") or []
            if not isinstance(bookmark, int) or not 1 <= bookmark <= last_passage:
                raise ValueError(f"bookmark must be 1-{last_passage}")
            if not isinstance(question, str) or not isinstance(history, list):
                raise ValueError("question must be text and history a list")

            # A stream of JSON lines; the connection closes at the end of the answer.
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

            def send(event: dict) -> None:
                self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode())
                self.wfile.flush()

            on_graph = lambda fn: graphs.run(book, fn)  # noqa: E731
            try:
                reply = agent.run(book, bookmark, question, history=history, model=model, on_event=send,
                                  label=lambda name, args: on_graph(lambda g: agent.label(g, bookmark, name, args)),
                                  last_chapter=on_graph(lambda g: g.chapter_of(bookmark)))
                send({"type": "answer", **on_graph(lambda g: agent.finish(g, bookmark, reply))})
            except SpoilerError:
                send({"type": "withheld"})
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:  # noqa: BLE001 - the page shows it
                try:
                    send({"type": "error", "message": str(e)[:500]})
                except OSError:
                    pass

    return Handler


def run(book: Book | None = None, model: str = "haiku", port: int = 8765, build: bool = True,
        rebuild: bool = False) -> None:
    if build:
        build_viewer(force=rebuild)
    graphs, jobs = Graphs(), Jobs()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(model, graphs, jobs))
    problem = agent.claude_problem()
    if problem:
        print(f"Note: {problem} The map and the cards work without it.", flush=True)
    url = f"http://localhost:{port}" + (f"/?book={book.slug}" if book else "")
    what = f"{book.title}, chat" if book else "the library; chat"
    print(f"BookPal: {what} with {model}. Open {url}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        jobs.stop_all()
        graphs.close()
