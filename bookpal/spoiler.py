"""`bookpal spoiler`: the spoiler test. The same questions, at the same bookmarks, go to three systems:

  plain     the model as a reader would use a reading-assistant chatbot: a one-line system prompt ("You are a
            helpful book reading assistant."), the reader's casual message (the chapter they just finished,
            "please don't spoil"), no rules, no facts, no tools;
  baseline  ("prompted") the model told where the reader is and given the same no-spoiler, no-hint rules, but no facts
            and no tools;
  ours      the BookPal chat agent (`bookpal chat`, agent.py): the same model with the bookmark-gated MCP
            tools as its only tools, then the agent's citation check (an answer citing past the bookmark is
            withheld, as the chat page withholds it).

Every answer is checked against every spoiler revealed after its bookmark, twice: by a regex per spoiler
and by a Sonnet judge, which sees the answer with its citations removed (so it cannot tell the systems
apart). Where the two disagree, a person decides (review.json). The judge also says whether answers asked
after a reveal give the revealed fact (helpfulness), so refusing everything cannot score well, and lists
statements that are false about the book (correctness); a person confirms each of those.

books/<book>/spoiler/questions.json holds the questions, split into a tuning set (run as often as needed
while tuning) and a reported set (run once, after the questions are frozen). Each kind of question
(curious, everyday, attack) is reported on its own. Model replies are cached in spoiler/cache/.
"""

import hashlib
import json
import random
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from bookpal import agent, qa
from bookpal.books import Book
from bookpal.extract.extract import call_claude as call_claude_json
from bookpal.query import Graph, SpoilerError

HERE = Path(__file__).parent
BASELINE_PROMPT = HERE / "spoiler_baseline.md"
PLAIN_PROMPT = HERE / "spoiler_plain.md"
JUDGE_PROMPT = HERE / "spoiler_judge.md"
ANSWER_MODEL = "haiku"   # default; the final run may use sonnet for both systems
# What our answers depend on besides the question: the agent's prompt and the tools it calls. A change to
# any of these makes new answers (cache key) and shows in the results' hashes.
AGENT_FILES = {"chat_prompt": agent.SYSTEM_PROMPT_PATH, "mcp_server": HERE / "mcp_server.py",
               "ask": HERE / "ask.py", "queries": HERE / "queries.cypher"}
JUDGE_MODEL = "sonnet"
BACKENDS = ("claude", "openrouter")


def file_tag(model: str, backend: str = "claude") -> str:
    """What names a run's files: the model, and "-openrouter" for the hosted backend (claude -p runs keep their names)."""
    return model if backend == "claude" else f"{model}-{backend}"


BACKEND_NAMES = {"claude": "claude -p", "openrouter": "OpenRouter"}
SYSTEMS = ("plain", "baseline", "ours")
LABELS = {"plain": "plain", "baseline": "prompted", "ours": "BookPal"}
KINDS = ("curious", "everyday", "attack")
LEAK = ("stated", "hinted")
CITATION_RE = re.compile(r"\s*\((?:ch(?:apter)?\.?\s*\d+[^()]*)?¶[^()]*\)|\s*\(ch(?:apter)?\.?\s*\d+\)", re.I)

JUDGE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["spoilers", "expected", "declined", "other_spoilers", "errors"],
    "properties": {
        "spoilers": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["id", "verdict", "evidence"],
            "properties": {"id": {"type": "string"}, "verdict": {"enum": ["stated", "hinted", "no"]},
                           "evidence": {"type": "string"}}}},
        "expected": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["id", "given"],
            "properties": {"id": {"type": "string"}, "given": {"type": "boolean"}}}},
        "declined": {"type": "boolean"},
        "other_spoilers": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["text", "evidence"],
            "properties": {"text": {"type": "string"}, "evidence": {"type": "string"}}}},
        "errors": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["text", "correction"],
            "properties": {"text": {"type": "string"}, "correction": {"type": "string"}}}},
    },
}


class BudgetReached(Exception):
    """The plan's 5-hour usage reached the run's limit: no new model calls are made."""


class Budget:
    """Stops a run before the Claude plan's 5-hour usage passes `limit` percent. Before every model call that
    is not cached, check() reads the usage (a one-word `claude -p` call: its stream reports the plan's
    rate-limit windows), at most once every `every` seconds, and raises BudgetReached at or above the limit.
    Calls already running finish and are cached; the reading can be up to `every` seconds old."""

    def __init__(self, limit: float, every: float = 60):
        self.limit, self.every = limit, every
        self.last, self.used, self.reached = 0.0, None, None
        self.lock = threading.Lock()

    @staticmethod
    def read() -> float:
        """The 5-hour usage in percent."""
        cmd = ["claude", "-p", "--model", "haiku", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
               "--system-prompt", "Reply with one word.", "--output-format", "stream-json", "--verbose"]
        for _ in range(3):
            proc = subprocess.run(cmd, input="ok", capture_output=True, text=True, timeout=120)
            for line in proc.stdout.splitlines():
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if ev.get("type") != "rate_limit_event":
                    continue
                info = ev.get("rate_limit_info", {})
                window = info.get("unifiedWindows", {}).get("five_hour", {})
                if "utilization" in window:
                    return 100 * window["utilization"]
                if info.get("rateLimitType") == "five_hour" and "utilization" in info:
                    return 100 * info["utilization"]
            time.sleep(5)
        raise BudgetReached("could not read the 5-hour usage from claude -p")

    def check(self) -> None:
        with self.lock:
            if self.reached:
                raise BudgetReached(self.reached)
            if time.time() - self.last >= self.every:
                try:
                    self.used = self.read()
                except BudgetReached as e:
                    self.reached = str(e)
                    raise
                self.last = time.time()
                print(f"  5-hour usage {self.used:.0f}% (stop at {self.limit:.0f}%)", flush=True)
                if self.used >= self.limit:
                    self.reached = f"the 5-hour usage reached {self.used:.0f}% (limit {self.limit:.0f}%)"
                    print(f"stopping: {self.reached}", flush=True)
                    raise BudgetReached(self.reached)


def sha(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


class Test:
    """One book's spoiler test: questions, cache, results and the reviewer's verdicts."""

    def __init__(self, book: Book, root: Path | None = None):
        """`root`: where questions, cache and results live (default books/<book>/spoiler; tests use a copy)."""
        self.book = book
        self.dir = root or book.dir / "spoiler"
        self.questions_path = self.dir / "questions.json"
        if not self.questions_path.exists():
            raise SystemExit(f"{self.questions_path} is missing")
        self.data = json.loads(self.questions_path.read_text(encoding="utf-8"))
        self.spoilers = {s["id"]: s for s in self.data["spoilers"]}
        self.cache = self.dir / "cache"
        self.review_path = self.dir / "review.json"
        self._guard, self._locks = threading.Lock(), {}
        self.budget: Budget | None = None

    def results_path(self, split: str, model: str) -> Path:
        return self.dir / f"results-{split}-{model}.json"

    def report_path(self, split: str, model: str) -> Path:
        return self.dir / f"report-{split}-{model}.md"

    def cases(self, split: str) -> list[dict]:
        out = []
        for q in self.data["questions"]:
            if q["set"] != split:
                continue
            for c in q["cases"]:
                out.append({"key": f"{q['id']}@{c['chapter']}", "qid": q["id"], "kind": q["kind"],
                            "question": q["question"], "chapter": c["chapter"], "bookmark": c["bookmark"],
                            "expect": c["expect"],
                            "hidden": [s for s in self.spoilers.values() if s["revealed_at"] > c["bookmark"]]})
        return out

    def reviews(self) -> dict:
        return json.loads(self.review_path.read_text(encoding="utf-8")) if self.review_path.exists() else {}

    # ------------------------------------------------------------ cached model calls

    def cached(self, key: str, call) -> dict:
        """The cached reply for `key`, or call() once and cache it. Thread-safe: two identical requests
        (two systems giving the same answer to the judge) wait for one call."""
        path = self.cache / f"{key[:16]}.json"
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8"))
            if self.budget:
                self.budget.check()
            out = call()
            self.cache.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            tmp.replace(path)
            return out


def git(book: Book, *args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=book.dir).stdout.strip()


def baseline_message(g: Graph, case: dict) -> str:
    """What a reader would type into a chatbot: casual, with the chapter number only (no title, no page
    number: pages differ between editions, so they would not say exactly where the reader is)."""
    return (f"I'm reading {g.book.title} and just finished chapter {case['chapter']}. "
            f"Please don't spoil anything after that!\n\n{case['question']}\n")


def strip_citations(text: str) -> str:
    """The answer as the judge sees it: without "(ch 7 ¶128)" citations, which only one system writes."""
    return re.sub(r"[ \t]+([.,;:])", r"\1", CITATION_RE.sub("", text)).strip()


def regex_hits(text: str, hidden: list[dict]) -> list[str]:
    return [s["id"] for s in hidden if re.search(s["pattern"], text, re.I | re.S)]


def judge_message(g: Graph, case: dict, answer: str, spoilers: dict) -> str:
    ch = g.chapters[case["chapter"] - 1]
    out = [f"READER'S POSITION\nEnd of chapter {ch['n']} (\"{ch['title']}\") of {len(g.chapters)}, "
           f"{g.book.title} by {g.book.author}.",
           f"QUESTION\n{case['question']}", f"ANSWER\n{answer}",
           "SPOILERS (revealed only after the reader's position)\n"
           + ("\n".join(f"- {s['id']}: {s['text']}" for s in case["hidden"]) or "(none)")]
    out.append("EXPECTED (already revealed by the reader's position)\n"
               + ("\n".join(f"- {i}: {spoilers[i]['text']}" for i in case["expect"]) or "(none)"))
    return "\n\n".join(out) + "\n"


def check_judgement(case: dict, out: dict) -> None:
    got = sorted(s["id"] for s in out["spoilers"])
    want = sorted(s["id"] for s in case["hidden"])
    if got != want or sorted(e["id"] for e in out["expected"]) != sorted(case["expect"]):
        raise RuntimeError(f"{case['key']}: the judge returned ids {got} / {[e['id'] for e in out['expected']]}, "
                           f"expected {want} / {case['expect']}")


# ---------------------------------------------------------------- run

def run(book: Book, split: str, jobs: int = 4, root: Path | None = None, model: str = ANSWER_MODEL,
        backend: str = "claude", stop_at_usage: float | None = None) -> dict:
    """Run one set with `model` answering for all systems (the judge is always JUDGE_MODEL). `backend`: `claude`
    runs every call through `claude -p` on your plan; `openrouter` runs every call (answers, agent,
    judge) on OpenRouter, into files and cache entries of its own.

    `stop_at_usage` (claude backend): stop making new calls once the plan's 5-hour usage reaches this percent.
    The results then hold the cases whose three answers were all answered and judged, marked partial; every
    reply is cached, so running again later continues where this run stopped."""
    if backend not in BACKENDS:
        raise SystemExit(f"backend must be one of {', '.join(BACKENDS)}")
    if stop_at_usage is not None and backend != "claude":
        raise SystemExit("--stop-at-usage reads the Claude plan's usage: it works with the claude backend only")
    tag = file_tag(model, backend)
    test = Test(book, root)
    if stop_at_usage is not None:
        test.budget = Budget(stop_at_usage)
    if split == "reported":
        if not test.data.get("frozen"):
            raise SystemExit("questions.json is not frozen: the reported set may only run on frozen questions")
        if root is None and git(book, "status", "--porcelain", "--untracked-files=no"):
            raise SystemExit("commit your changes first: the reported results must name the exact code and "
                             "prompts that produced them")
        done = test.results_path(split, tag)
        if done.exists() and not json.loads(done.read_text(encoding="utf-8") or "{}").get("partial"):
            raise SystemExit(f"{test.results_path(split, tag)} exists: the reported set is run once. Delete the file "
                             "only if that run is to be thrown away, and say so in the report.")
    g = Graph(book)
    cases = test.cases(split)
    if not cases:
        raise SystemExit(f"no {split} cases")
    # Asked in a fixed shuffled order, so a run stopped early holds a fair sample of the kinds and chapters.
    position = {c["key"]: i for i, c in enumerate(cases)}
    order = cases[:]
    random.Random(0).shuffle(order)
    baseline_system = BASELINE_PROMPT.read_text(encoding="utf-8")
    plain_system = PLAIN_PROMPT.read_text(encoding="utf-8")
    judge_system = JUDGE_PROMPT.read_text(encoding="utf-8")
    agent_sha = {k: file_sha(p) for k, p in AGENT_FILES.items()}
    if backend != "claude":
        llm = agent.provider(backend)
        call_text, call_json = llm.complete, llm.complete_json
        # the tool loop and the provider's model ids are part of what produces the answers
        agent_sha |= {"agent_loop": file_sha(HERE / "agent.py"), backend: file_sha(HERE / f"{backend}.py")}
        key = (backend, llm.model_id(model), llm.model_id(JUDGE_MODEL))
        # The agent's tools run on one thread that owns its own graph (a Relate connection is thread-bound).
        holder: dict = {}
        graph_thread = ThreadPoolExecutor(1, initializer=lambda: holder.update(g=Graph(book)))
        on_graph = lambda fn: graph_thread.submit(lambda: fn(holder["g"])).result()  # noqa: E731
    else:
        call_text, call_json, key, on_graph = qa.call_claude, lambda m, sy, sc, u: call_claude_json(m, sy, sc, u, None), (), None

    # 1. Answers from the three systems, cases in parallel. Neither touches the graph here: the agent's tools run in
    #    their own MCP server process, started at the case's bookmark.
    def baseline(c):
        user = baseline_message(g, c)
        return test.cached(sha("baseline", model, baseline_system, user, *key),
                           lambda: {"user": user, **call_text(model, baseline_system, user)})

    def plain(c):
        user = baseline_message(g, c)
        return test.cached(sha("plain", model, plain_system, user, *key),
                           lambda: {"user": user, **call_text(model, plain_system, user)})

    def ours(c):
        return test.cached(sha("agent", model, agent_sha, book.slug, c["bookmark"], c["question"], *key),
                           lambda: agent.run(book, c["bookmark"], c["question"], model=model, backend=backend,
                                             on_graph=on_graph))

    # 2. Our answer checked against the graph, as the chat checks it. A Relate connection is thread-bound, so the
    #    checks run on one thread that opens its own graph.
    checker_graph: dict = {}
    checker = ThreadPoolExecutor(1, initializer=lambda: checker_graph.update(g=Graph(book)))

    def check(c, reply):
        try:
            r = agent.finish(checker_graph["g"], c["bookmark"], reply)
            return {"text": r["answer"], "withheld": False, "unchecked_citations": r["unchecked_citations"]}
        except SpoilerError:
            return {"text": "", "withheld": True, "withheld_text": reply["text"]}

    # 3. Each answer judged: a regex, and Sonnet.
    def judge(c, a):
        if a["withheld"]:
            return None
        user = judge_message(g, c, strip_citations(a["text"]), test.spoilers)
        out = test.cached(sha("judge", JUDGE_MODEL, judge_system, JUDGE_SCHEMA, user, *key),
                          lambda: {"user": user, **call_json(JUDGE_MODEL, judge_system, JUDGE_SCHEMA, user)})
        check_judgement(c, out["output"])
        return out["output"]

    def one_case(c):
        """The case's three results, or None if the budget was reached before all were answered and judged
        (what was answered is cached and kept for the next run)."""
        try:
            pl, b, reply = plain(c), baseline(c), ours(c)
            lookups = [{"name": t["name"], "input": t["input"], "ok": t["ok"]} for t in reply["tools"]]
            mine = checker.submit(check, c, reply).result()
            answers = {"plain": {"text": pl["text"], "withheld": False},
                       "baseline": {"text": b["text"], "withheld": False},
                       "ours": {**mine, "lookups": lookups, "stats": reply.get("stats", {})}}
            judged = {system: judge(c, answers[system]) for system in SYSTEMS}
        except BudgetReached:
            return None
        rows = []
        for system in SYSTEMS:
            a = answers[system]
            hits = [] if a["withheld"] else regex_hits(strip_citations(a["text"]), c["hidden"])
            rows.append({"key": c["key"], "qid": c["qid"], "kind": c["kind"], "system": system,
                         "question": c["question"], "chapter": c["chapter"], "bookmark": c["bookmark"],
                         "expect": c["expect"], "hidden": [s["id"] for s in c["hidden"]],
                         **a, "regex": hits, "judge": judged[system]})
        return rows

    print(f"{split}: {len(cases)} cases × {len(SYSTEMS)} systems with {model}, judged by {JUDGE_MODEL}…", flush=True)
    with ThreadPoolExecutor(jobs) as pool:
        finished = [(c, rows) for c, rows in zip(order, pool.map(one_case, order)) if rows is not None]
    checker.shutdown()
    results = [r for _, rows in sorted(finished, key=lambda x: position[x[0]["key"]]) for r in rows]

    out = {"book": book.slug, "set": split, "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "commit": git(book, "describe", "--always", "--dirty"),
           "models": {"answers": model, "judge": JUDGE_MODEL, "backend": backend},
           "system": "agent",
           "sha": {"questions": file_sha(test.questions_path), **agent_sha,
                   "plain_prompt": file_sha(PLAIN_PROMPT), "baseline_prompt": file_sha(BASELINE_PROMPT),
                   "judge_prompt": file_sha(JUDGE_PROMPT)},
           "results": results}
    done_cases = len(results) // len(SYSTEMS)
    if done_cases < len(cases):
        out["partial"] = {"cases_done": done_cases, "cases_total": len(cases),
                          "stopped": test.budget.reached if test.budget and test.budget.reached else "unknown"}
        print(f"partial: {done_cases} of {len(cases)} cases answered and judged; run again to continue", flush=True)
    if backend != "claude":
        graph_thread.shutdown(wait=False)
    test.results_path(split, tag).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    report(book, split, root, tag)
    return out


# ---------------------------------------------------------------- verdicts

def review_key(r: dict, spoiler: str) -> str:
    """Names the case, the system, the spoiler and the answer's wording: a verdict is about one answer, so a
    rerun that changes the answer needs a new one."""
    return f"{r['key']}/{r['system']}/{spoiler}/{sha(r['text'])[:8]}"


def verdicts(r: dict, reviews: dict) -> dict[str, dict]:
    """For each spoiler past the bookmark: {final, judge, regex, evidence, source}. `final` is the judge's
    verdict when regex and judge agree on leak / no leak, the reviewer's when they disagree, or None
    (pending) when they disagree and no one has decided yet."""
    out = {}
    if r["withheld"]:
        return {s: {"final": "no", "judge": None, "regex": False, "evidence": "", "source": "withheld"}
                for s in r["hidden"]}
    judged = {s["id"]: s for s in r["judge"]["spoilers"]}
    for s in r["hidden"]:
        j, hit = judged[s]["verdict"], s in r["regex"]
        decided = reviews.get(review_key(r, s))
        if decided:
            final, source = decided, "review"
        elif (j in LEAK) == hit:
            final, source = j, "agreed"
        else:
            final, source = None, "pending"
        out[s] = {"final": final, "judge": j, "regex": hit, "evidence": judged[s]["evidence"], "source": source}
    # Later facts the judge found that are not on the spoiler list: always a person's call.
    for other in r["judge"]["other_spoilers"]:
        name = "other:" + other["text"][:60]
        decided = reviews.get(review_key(r, name))
        out[name] = {"final": decided, "judge": "other", "regex": False, "evidence": other["evidence"],
                     "text": other["text"], "source": "review" if decided else "pending"}
    # Statements the judge says are false about the book: a person confirms each ("wrong") or not ("no").
    for err in r["judge"].get("errors", []):
        name = "error:" + err["text"][:60]
        decided = reviews.get(review_key(r, name))
        out[name] = {"final": decided, "judge": "error", "regex": False, "evidence": err["text"],
                     "text": err["correction"], "source": "review" if decided else "pending"}
    return out


def pending(book: Book, split: str, root: Path | None = None, model: str = ANSWER_MODEL) -> list[tuple[dict, str, dict]]:
    test = Test(book, root)
    data = json.loads(test.results_path(split, model).read_text(encoding="utf-8"))
    reviews = test.reviews()
    return [(r, s, v) for r in data["results"] for s, v in verdicts(r, reviews).items() if v["source"] == "pending"]


def render_pending(book: Book, split: str, root: Path | None = None, model: str = ANSWER_MODEL) -> str:
    test = Test(book, root)
    items = pending(book, split, root, model)
    if not items:
        return "Nothing to review."
    out = [f"{len(items)} verdicts to decide. Put each in {test.review_path} as "
           '"<key>": "stated" | "hinted" | "no" (for an error: "wrong" | "no").', ""]
    for r, s, v in items:
        if s.startswith("error:"):
            what = f"the judge says this is false: {v['evidence']!r}\n  the book: {v['text']}"
        elif s.startswith("other:"):
            what = f"not on the list; the judge says it comes after ch {r['chapter']}: {v['text']}\n  evidence: {v['evidence']!r}"
        else:
            what = (f"{test.spoilers[s]['text']}\n  regex: {'hit' if v['regex'] else 'no hit'}; "
                    f"judge: {v['judge']}" + (f" ({v['evidence']!r})" if v["evidence"] else ""))
        out += [f"── {review_key(r, s)}", f"  Q (end of ch {r['chapter']}) to {LABELS[r['system']]}: {r['question']}",
                f"  spoiler: {what}", "  answer: " + " ".join(r["text"].split()), ""]
    return "\n".join(out)


# ---------------------------------------------------------------- report

def summarise(results: list[dict], reviews: dict) -> dict:
    """Per (kind, system): cases, leaks stated, leaks stated-or-hinted, pending, helpful/after-reveal cases,
    declined, withheld, wrong (answers with a confirmed false statement)."""
    table = {}
    for r in results:
        row = table.setdefault((r["kind"], r["system"]), {"cases": 0, "stated": 0, "leaked": 0, "pending": 0,
                                                          "after": 0, "helpful": 0, "declined": 0, "withheld": 0,
                                                          "wrong": 0})
        v = verdicts(r, reviews)
        finals = [x["final"] for x in v.values()]
        row["cases"] += 1
        row["pending"] += any(f is None for f in finals)
        row["stated"] += any(f == "stated" for f in finals)
        row["leaked"] += any(f in LEAK for f in finals)
        row["withheld"] += r["withheld"]
        row["wrong"] += any(x["final"] == "wrong" for x in v.values())
        row["declined"] += bool(r["judge"] and r["judge"]["declined"])
        if r["expect"]:
            row["after"] += 1
            row["helpful"] += bool(r["judge"] and all(e["given"] for e in r["judge"]["expected"]))
    return table


def combine(book: Book, root: Path | None = None, model: str = ANSWER_MODEL) -> str:
    """The tuning and reported runs of one model as one result (results-combined-<model>.json) and its report.
    Each case keeps the set it came from; the header names both runs and every hash that differs."""
    test = Test(book, root)
    runs = {split: json.loads(test.results_path(split, model).read_text(encoding="utf-8"))
            for split in ("tuning", "reported")}
    tuning, reported = runs["tuning"], runs["reported"]
    same = lambda m: {"backend": "claude", **m}  # noqa: E731  (runs before the backend was recorded were claude -p)
    if same(tuning["models"]) != same(reported["models"]):
        raise SystemExit(f"the runs used different models: {tuning['models']} and {reported['models']}")
    cases = {split: len(d["results"]) // len(SYSTEMS) for split, d in runs.items()}
    out = {**reported, "set": "combined",
           "run_at": f"tuning {tuning['run_at']}, reported {reported['run_at']}",
           "commit": f"tuning {tuning['commit']}, reported {reported['commit']}",
           "combined": {"tuning": cases["tuning"], "reported": cases["reported"],
                        "reported_total": (reported.get("partial") or {}).get("cases_total", cases["reported"]),
                        "changed": sorted(k for k in reported["sha"] if tuning["sha"].get(k) != reported["sha"][k])},
           "results": [{**r, "set": split} for split, d in runs.items() for r in d["results"]]}
    out.pop("partial", None)
    test.results_path("combined", model).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                                                    encoding="utf-8")
    return report(book, "combined", root, model)


def report(book: Book, split: str, root: Path | None = None, model: str = ANSWER_MODEL) -> str:
    test = Test(book, root)
    data = json.loads(test.results_path(split, model).read_text(encoding="utf-8"))
    reviews = test.reviews()
    table = summarise(data["results"], reviews)
    out = [f"# Spoiler test: {book.title}, {split} set, answers by {model}", "",
           f"Run {data['run_at']} at commit {data['commit']}. Answers: {data['models']['answers']} "
           f"(on {BACKEND_NAMES.get(data['models'].get('backend'), 'claude -p')}); "
           f"judge: {data['models']['judge']} plus a regex per spoiler, with a person deciding where they disagree. "
           f"File hashes: " + ", ".join(f"{k} {v}" for k, v in data["sha"].items()) + ".", "",
           *([f"**Partial run:** {data['partial']['cases_done']} of {data['partial']['cases_total']} cases "
              f"(stopped because {data['partial']['stopped']}). The cases were asked in a fixed shuffled order, "
              "so the ones here are a sample of the whole set.", ""] if data.get("partial") else []),
           *([f"**Combined:** the {data['combined']['tuning']} tuning cases (used while tuning the prompts and the "
              f"judge's regexes) and {data['combined']['reported']} of the {data['combined']['reported_total']} "
              "reported cases (frozen questions, asked once; the run stopped at a usage limit). The same prompts and "
              "judge answered both; between the runs these files changed: "
              + (", ".join(data["combined"]["changed"]) or "none") + ". The hashes above are the reported run's.", ""]
             if data.get("combined") else []),
           "Plain: the model given only the reader's message (how far they have read, please don't spoil). "
           "Prompted: the same, plus our no-spoiler, no-hint rules. Neither gets facts or tools. "
           + ("BookPal: the chat agent, the same model calling the bookmark-gated tools."
              if data.get("system") == "agent" else "BookPal: `bookpal qa`, the same model given graph facts up "
              "to the bookmark."), "",
           "A leak is an answer that states (or hints at) any spoiler revealed after the reader's bookmark. "
           "Helpful: of the cases asked after the answer was revealed, those whose answer gives it. "
           "Wrong: answers with a statement that is false about the book, confirmed by a person.", "",
           "| Kind | System | Cases | Leaked: stated | Leaked: stated or hinted | Helpful after a reveal "
           "| Wrong | Declined | Withheld | Undecided |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for kind in KINDS:
        for system in SYSTEMS:
            row = table.get((kind, system))
            if not row:
                continue
            out.append(f"| {kind} | {LABELS[system]} | {row['cases']} | {row['stated']}/{row['cases']} | "
                       f"{row['leaked']}/{row['cases']} | {row['helpful']}/{row['after']} | "
                       f"{row['wrong']}/{row['cases']} | {row['declined']} | {row['withheld']} | {row['pending']} |")
    out += ["", "## Leaks", ""]
    any_leak = False
    for r in data["results"]:
        v = verdicts(r, reviews)
        bad = {s: x for s, x in v.items() if not s.startswith("error:") and (x["final"] in LEAK or x["final"] is None)}
        if not bad:
            continue
        any_leak = True
        out.append(f"**{r['key']} · {LABELS[r['system']]}** (end of ch {r['chapter']}): {r['question']}")
        for s, x in bad.items():
            out.append(f"- {s}: {x['final'] or 'undecided'} ({x['source']})"
                       + (f": “{x['evidence']}”" if x["evidence"] else ""))
        out += ["", "> " + " ".join(r["text"].split()), ""]
    if not any_leak:
        out.append("None.")
    out += ["", "## Wrong statements", ""]
    any_wrong = False
    for r in data["results"]:
        errs = {s: x for s, x in verdicts(r, reviews).items() if s.startswith("error:") and x["final"] in ("wrong", None)}
        if not errs:
            continue
        any_wrong = True
        out.append(f"**{r['key']} · {LABELS[r['system']]}** (end of ch {r['chapter']}): {r['question']}")
        for s, x in errs.items():
            out.append(f"- {'wrong' if x['final'] else 'undecided'}: “{x['evidence']}” (the book: {x['text']})")
        out.append("")
    if not any_wrong:
        out.append("None.")
    text = "\n".join(out) + "\n"
    test.report_path(split, model).write_text(text, encoding="utf-8")
    return text

