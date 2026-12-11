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

import collections
import hmac
import json
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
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


class Hosted:
    """The settings of a public copy of one book (`bookpal serve hound --hosted`): the page may only chat, behind
    an access code, within limits that cap what the AWS account can be made to spend. Everything is kept in
    this process's memory (one server process)."""

    def __init__(self, slug: str, hosts, code: str | None = None, per_ip: int = 20, window: int = 3600,
                 daily: int = 400, concurrent: int = 4):
        self.slug, self.hosts, self.code = slug, {h.lower() for h in hosts}, code or None
        self.per_ip, self.window, self.daily = per_ip, window, daily
        self.slots = threading.BoundedSemaphore(concurrent)
        self.lock = threading.Lock()
        self.by_ip: dict[str, collections.deque] = {}
        self.day, self.today = None, 0

    @classmethod
    def from_env(cls, slug: str, hosts) -> "Hosted":
        env = os.environ.get
        return cls(slug, hosts, code=env("BOOKPAL_ACCESS_CODE"), per_ip=int(env("BOOKPAL_PER_IP", 20)),
                   daily=int(env("BOOKPAL_DAILY_CAP", 400)), concurrent=int(env("BOOKPAL_CONCURRENT", 4)))

    def code_ok(self, given: str | None) -> bool:
        return self.code is None or hmac.compare_digest((given or "").encode(), self.code.encode())

    def admit(self, ip: str, now: float | None = None) -> tuple[int, str] | None:
        """Count one question from `ip`, or (status, why) if it must be refused. Refused questions are not counted."""
        now = time.time() if now is None else now
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        with self.lock:
            if self.day != day:
                self.day, self.today = day, 0
            if self.today >= self.daily:
                return 429, "The demo has used up its questions for today. Please come back tomorrow, or run BookPal locally."
            recent = self.by_ip.setdefault(ip, collections.deque())
            while recent and recent[0] <= now - self.window:
                recent.popleft()
            if len(recent) >= self.per_ip:
                return 429, f"That is {self.per_ip} questions in the last hour from your address. Please wait a little."
            recent.append(now)
            self.today += 1
            if len(self.by_ip) > 5000:   # forget addresses that have been quiet for a window
                self.by_ip = {k: v for k, v in self.by_ip.items() if v and v[-1] > now - self.window}
        return None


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

    def start(self, book: Book, backend: str = "claude") -> None:
        """Build `book` in a child process, with the same model backend as the chat (claude or openrouter)."""
        busy = self.running()
        if busy:
            raise ValueError("Another book is being built. One book is built at a time: wait for it, or stop it.")
        if problem := pipeline.preflight(backend=backend):
            raise ValueError(problem)
        log = open(book.dir / "build.log", "a", encoding="utf-8")  # noqa: SIM115 - the child owns it
        proc = subprocess.Popen([sys.executable, "-m", "bookpal.cli", "build", book.slug, "--backend", backend], cwd=REPO_ROOT,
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


def make_handler(model: str, graphs: Graphs, jobs: Jobs, root: Path = BOOKS_DIR, backend: str | None = None,
                 hosted: Hosted | None = None):
    """`root`: the books folder (tests use their own). `backend`: claude or openrouter (default: BOOKPAL_BACKEND).
    `hosted`: the settings of a public copy (see Hosted); None for the reader's own computer."""
    backend = backend or agent.default_backend()

    def find(slug):
        if hosted and slug != hosted.slug:
            return None   # a public copy shows its one book
        return book_or_none(slug, root)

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
            if host not in LOCAL_HOSTS and not (hosted and host in hosted.hosts):
                self.send_json(403, {"error": "BookPal answers only requests to localhost."})
                return False
            return True

        def client_ip(self) -> str:
            """The visitor's address: behind the proxy, the last X-Forwarded-For entry (the one the proxy added;
            earlier ones can be made up by the visitor)."""
            forwarded = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            return forwarded or self.client_address[0]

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
                books = [b for b in all_books(root) if not hosted or b.slug == hosted.slug]
                return self.send_json(200, {"books": [pipeline.summary(b) for b in books],
                                            "building": jobs.running(), "model": model, "backend": backend, "hosted": bool(hosted),
                                            "problem": agent.backend_problem(backend)})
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
                info = {"book": book.slug, "title": book.title, "model": model, "backend": backend,
                        "problem": agent.backend_problem(backend), "hosted": bool(hosted)}
                if hosted:
                    info["needs_code"] = hosted.code is not None
                    info["code_ok"] = hosted.code_ok(self.headers.get("X-Access-Code"))
                return self.send_json(200, info)
            if m := re.fullmatch(r"/books/([^/]+)/graph\.json", path):
                book = find(m.group(1))
                if not book or not book.built or pipeline.read_status(book)["state"] != "ready":
                    return self.send_json(404, {"error": "this book is not built yet"})
                return self.send_file(book.dir / "graph.json")
            try:
                file = (DIST / path.lstrip("/")).resolve()
                found = file.is_relative_to(DIST.resolve()) and file.is_file()
            except (OSError, ValueError):  # a name too long, or a NUL byte: a scanner, not a page
                found = False
            if not found:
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
                if hosted:
                    return self.send_json(403, {"error": "This is a read-only demo: adding and building books "
                                                         "works only on your own computer."})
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
            jobs.start(book, backend)
            self.send_json(200, pipeline.summary(book))

        def stop(self, book: Book):
            jobs.stop(book.slug)
            self.send_json(200, pipeline.summary(book))

        def remove(self, book: Book):
            graphs.close(book.slug)
            pipeline.remove(book)
            self.send_json(200, {"removed": book.slug})

        def chat(self):
            if hosted:
                if not hosted.code_ok(self.headers.get("X-Access-Code")):
                    return self.send_json(401, {"error": "The chat needs the access code from the project page."})
                if refused := hosted.admit(self.client_ip()):
                    return self.send_json(refused[0], {"error": refused[1]})
                if not hosted.slots.acquire(blocking=False):
                    return self.send_json(429, {"error": "The chat is busy answering other readers. Try again in a moment."})
                try:
                    return self.answer()
                finally:
                    hosted.slots.release()
            return self.answer()

        def answer(self):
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
                                  backend=backend, on_graph=on_graph,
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
        rebuild: bool = False, backend: str | None = None, public_hosts: list[str] | None = None) -> None:
    """`public_hosts`: serve a public copy of `book` (read-only, behind BOOKPAL_ACCESS_CODE, with limits) that
    answers requests addressed to these host names as well as localhost. Listens on 127.0.0.1 only: put a
    proxy (Caddy) in front of it."""
    backend = backend or agent.default_backend()
    if build:
        build_viewer(force=rebuild)
    hosted = None
    if public_hosts:
        if not book:
            raise SystemExit("a public copy serves one book: name it, e.g. `bookpal serve hound --public-host ...`")
        hosted = Hosted.from_env(book.slug, public_hosts)
        if hosted.code is None:
            print("Warning: BOOKPAL_ACCESS_CODE is not set, so anyone can use the chat (the limits still apply).", flush=True)
    graphs, jobs = Graphs(), Jobs()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(model, graphs, jobs, backend=backend, hosted=hosted))
    problem = agent.backend_problem(backend)
    if problem:
        print(f"Note: {problem} The map and the cards work without it.", flush=True)
    if backend != "claude":
        agent.embed_future()   # load the search model now, not on the first question
    url = f"http://localhost:{port}" + (f"/?book={book.slug}" if book else "")
    what = f"{book.title}, chat" if book else "the library; chat"
    print(f"BookPal: {what} with {model} on {backend}. Open {url}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        jobs.stop_all()
        graphs.close()
