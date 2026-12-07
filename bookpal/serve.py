"""`bookpal serve`: the viewer and its chat, on this computer only.

  GET  /             the built viewer (viewer/dist; built first if missing or older than its sources)
  GET  /api/info     {book, title, model, problem}: problem says why the chat cannot run (no claude, not
                     signed in), or is null
  POST /api/chat     {bookmark, question, history} -> a stream of JSON lines:
                       {"type": "tool", "id", "name"}       a lookup started
                       {"type": "tool_done", "id", "ok"}    it returned
                       {"type": "text", "text"}             the next checked sentence(s) of the answer
                       {"type": "text_reset"}               clear the streamed text
                       {"type": "answer", ...}              agent.finish's result
                       {"type": "withheld"}                 the answer cited past the bookmark
                       {"type": "error", "message"}

The server does the model's work only. Every graph query the page shows runs in the browser (Relate's
WebAssembly build), and every one the model makes runs in the MCP server `claude -p` starts. The server opens
book.rl itself only to check each answer, on one thread (a Relate connection is tied to its thread).
"""

import json
import mimetypes
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from bookpal import agent
from bookpal.books import REPO_ROOT, Book
from bookpal.query import Graph, SpoilerError

VIEWER = REPO_ROOT / "viewer"
DIST = VIEWER / "dist"
SOURCES = [VIEWER / "src", VIEWER / "index.html", VIEWER / "package.json", VIEWER / "vite.config.js",
           REPO_ROOT / "bookpal" / "queries.cypher"]
MAX_BODY = 200_000


def newest(paths: list[Path]) -> float:
    times = []
    for p in paths:
        if p.is_dir():
            times += [f.stat().st_mtime for f in p.rglob("*") if f.is_file()]
        elif p.exists():
            times.append(p.stat().st_mtime)
    return max(times, default=0)


def build_viewer(book: Book, force: bool = False) -> None:
    index = DIST / "index.html"
    sources = SOURCES + [book.dir / "graph.json"]
    if not force and index.exists() and index.stat().st_mtime >= newest(sources):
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


def make_handler(book: Book, model: str, graph_thread: ThreadPoolExecutor, graph: dict):
    def on_graph(fn):
        return graph_thread.submit(lambda: fn(graph["g"])).result()

    last_passage = on_graph(lambda g: g.last_passage)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # quiet: only errors
            pass

        def send_json(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/api/info":
                return self.send_json(200, {"book": book.slug, "title": book.title, "model": model,
                                            "problem": agent.claude_problem()})
            file = (DIST / path.lstrip("/")).resolve()
            if not file.is_relative_to(DIST.resolve()) or not file.is_file():
                file = DIST / "index.html"
            data = file.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(file.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            if "/assets/" in path:
                self.send_header("Cache-Control", "max-age=31536000, immutable")
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != "/api/chat":
                return self.send_json(404, {"error": "not found"})
            try:
                size = int(self.headers.get("Content-Length", 0))
                if size > MAX_BODY:
                    raise ValueError("the request is too large")
                body = json.loads(self.rfile.read(size))
                bookmark, question = body["bookmark"], body["question"]
                history = body.get("history") or []
                if not isinstance(bookmark, int) or not 1 <= bookmark <= last_passage:
                    raise ValueError(f"bookmark must be 1-{last_passage}")
                if not isinstance(question, str) or not isinstance(history, list):
                    raise ValueError("question must be text and history a list")
            except (ValueError, KeyError, TypeError) as e:
                return self.send_json(400, {"error": str(e)})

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


def run(book: Book, model: str = "haiku", port: int = 8765, build: bool = True, rebuild: bool = False) -> None:
    if build:
        build_viewer(book, force=rebuild)
    graph = {}
    graph_thread = ThreadPoolExecutor(1, initializer=lambda: graph.update(g=Graph(book)))
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(book, model, graph_thread, graph))
    problem = agent.claude_problem()
    if problem:
        print(f"Note: {problem} The map and the cards work without it.", flush=True)
    print(f"BookPal: {book.title}, chat with {model}. Open http://localhost:{port}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        graph_thread.shutdown(cancel_futures=True)
