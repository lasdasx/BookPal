"""bookpal command line.

  bookpal add mybook.epub                 add your own book (EPUB or .txt): confirm its chapters, then build it
  bookpal build mybook                    run every stage that is not done yet (resumes a stopped build)
  bookpal books                           the books there are, and where each one's build is
  bookpal ingest hound                    run fetch, split and embed
  bookpal ingest hound --steps split      run only some stages
  bookpal search hound "the missing boot" --bookmark 120
  bookpal extract hound --model haiku --chapters 1-3
  bookpal verify hound haiku
  bookpal review hound haiku
  bookpal load hound haiku
  bookpal ask hound who-is Stapleton --chapter 9
  bookpal ask hound connect Stapleton "Sir Henry" --chapter 15
  bookpal ask hound recap --chapter 9 [--since-chapter 7]
  bookpal ask hound map --passage 250
  bookpal ask hound search "a light on the moor" --chapter 9
  bookpal qa hound "how do I know Stapleton?" --chapter 9   plain-words answer from graph facts (Haiku)
  bookpal chat hound "who is Barrymore?" --chapter 9    the agent: it calls the gated tools (Haiku)
  bookpal serve [hound]                   the library, the viewer and the chat at http://localhost:8765
  bookpal spoiler hound run --set tuning  the spoiler test: plain LLM vs the chat agent, Sonnet judge + regex
  bookpal spoiler hound review --set tuning   verdicts where regex and judge disagree
  bookpal spoiler hound report --set tuning   rewrite the report after review.json changes
  bookpal mcp hound --chapter 9           spoiler-free MCP server (stdio), bookmark fixed at start
"""

import argparse
import json
import sys

from bookpal.books import get_book

STEPS = ["fetch", "split", "embed"]


def cmd_add(args: argparse.Namespace) -> None:
    from bookpal import pipeline
    from bookpal.ingest.importer import BookFileError

    try:
        book = pipeline.add(args.file, title=args.title, author=args.author, slug=args.slug, model=args.model)
    except (BookFileError, FileNotFoundError) as e:
        raise SystemExit(str(e)) from None
    print(f"Added {book.title} by {book.author} as books/{book.slug}/\n")
    rows = pipeline.section_rows(book)
    print_sections(rows)
    story = pipeline.parse_indices(args.sections) if args.sections else None
    if story is None and not args.yes:
        if not sys.stdin.isatty():
            raise SystemExit(f"\nConfirm the chapters with --yes, or choose them with --sections, then run "
                             f"`bookpal build {book.slug}`.")
        answer = input("\nBuild with the sections marked ✓? Press Enter, or type the sections to use "
                       "(e.g. 3-20,22): ").strip()
        story = pipeline.parse_indices(answer) if answer else None
    try:
        book = pipeline.choose(book, story)
    except ValueError as e:
        raise SystemExit(f"{e}. Fix it with `bookpal choose {book.slug} --sections …`.") from None
    chosen = [r for r in pipeline.section_rows(book) if r["story"]]
    words = sum(r["words"] for r in chosen)
    where = "on OpenRouter (paid per token)" if backend_of(args) == "openrouter" else "on your Claude plan"
    print(f"\n{len(chosen)} chapters, {words:,} words. Building with {book.extract_model}: about "
          f"{pipeline.estimate_minutes(words)} minutes {where}.")
    if args.no_build:
        print(f"Start it with `bookpal build {book.slug}`.")
        return
    build(book, calls=True, backend=backend_of(args))


def backend_of(args: argparse.Namespace) -> str:
    from bookpal import agent

    return args.backend or agent.default_backend()


def print_sections(rows: list[dict]) -> None:
    for r in rows:
        why = f"  (left out: {r['reason']})" if not r["story"] and r["reason"] else ""
        print(f"  {r['index']:>3} {'✓' if r['story'] else ' '} {r['words']:>7,} words  {r['title'][:60]}{why}")


def build(book, calls: bool, backend: str | None = None) -> None:
    from bookpal import pipeline

    try:
        pipeline.build(book, calls=calls, backend=backend)
    except KeyboardInterrupt:
        raise SystemExit(f"\nStopped. `bookpal build {book.slug}` picks up where it left off.") from None
    except RuntimeError as e:
        raise SystemExit(f"{pipeline.friendly(e)}\n`bookpal build {book.slug}` picks up where it left off.") from None


def cmd_choose(args: argparse.Namespace) -> None:
    from bookpal import pipeline

    book = get_book(args.book)
    if not book.sections_path.exists():
        raise SystemExit(f"{book.title} was not added from a file, so it has no sections to choose.")
    if args.sections:
        try:
            pipeline.choose(book, pipeline.parse_indices(args.sections))
        except ValueError as e:
            raise SystemExit(str(e)) from None
    print_sections(pipeline.section_rows(book))


def cmd_build(args: argparse.Namespace) -> None:
    from bookpal import pipeline

    book = get_book(args.book)
    if book.sections_path.exists() and not book.source_path.exists():
        pipeline.choose(book)
    build(book, calls=not args.no_calls, backend=backend_of(args))


def cmd_books(args: argparse.Namespace) -> None:
    from bookpal import pipeline
    from bookpal.books import all_books

    books = all_books()
    if not books:
        print("No books yet. Add one with `bookpal add <file.epub>`.")
    for b in books:
        s = pipeline.summary(b)
        state = s["state"]
        if state == "building":
            state = f"building: {s['stage_label'].lower()}" + (f", chapter {s['step']} of {s['steps']}" if s["steps"] else "")
        elif state in ("failed", "stopped"):
            state += f" at {s['stage']}: {s['error']}" if s.get("error") else f" at {s['stage']}"
        elif state == "ready" and s.get("chapters"):
            state = f"ready, {s['chapters']} chapters"
        elif state == "choosing":
            state = f"waiting for its chapters to be confirmed (`bookpal choose {b.slug}`)"
        elif state in ("ready_to_build", "new"):
            state = f"not built yet (`bookpal build {b.slug}`)"
        print(f"  {b.slug:<24} {b.title} by {b.author}: {state}")


def cmd_ingest(args: argparse.Namespace) -> None:
    from bookpal.ingest import embed, fetch, split

    book = get_book(args.book)
    steps = args.steps.split(",") if args.steps else STEPS
    unknown = set(steps) - set(STEPS)
    if unknown:
        raise SystemExit(f"Unknown steps: {', '.join(sorted(unknown))}. Choose from {', '.join(STEPS)}")
    for step in STEPS:
        if step not in steps:
            continue
        if step == "fetch":
            fetch.run(book, force=args.refetch)
        elif step == "split":
            split.run(book)
        elif step == "embed":
            embed.run(book)


def cmd_search(args: argparse.Namespace) -> None:
    from bookpal.ingest import embed

    book = get_book(args.book)
    embed.check(book)
    bookmark = args.bookmark if args.bookmark is not None else 10**9
    for score, p in embed.search(embed.model(), book, args.query, bookmark, k=args.k):
        snippet = p["text"].replace("\n\n", " ")[:220]
        print(f"{p['id']}  ch {p['chapter']:>2}  {score:.3f}  {snippet}…")


def parse_chapters(spec: str) -> list[int]:
    out = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return sorted(set(out))


def cmd_extract(args: argparse.Namespace) -> None:
    from bookpal.extract import extract

    extract.run(get_book(args.book), args.model, parse_chapters(args.chapters), effort=args.effort, force=args.force)


def cmd_verify(args: argparse.Namespace) -> None:
    from bookpal.extract import verify

    verify.run(get_book(args.book), args.run, force=args.force, model=args.model,
               chapters=parse_chapters(args.chapters) if args.chapters else None)


def cmd_load(args: argparse.Namespace) -> None:
    from bookpal.graph import load

    load.run(get_book(args.book), args.run)


def cmd_review(args: argparse.Namespace) -> None:
    from bookpal.extract import review

    review.run(get_book(args.book), args.runs)


def positive_int(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return n


def cmd_ask(args: argparse.Namespace) -> None:
    from bookpal import ask
    from bookpal.query import Graph

    g = Graph(get_book(args.book))
    try:
        bookmark = g.bookmark(chapter=args.chapter, passage=args.passage)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    if args.question == "who-is":
        answer, render = ask.who_is(g, bookmark, args.name), lambda a: ask.render_who_is(a, show_all=args.all)
    elif args.question == "connect":
        answer, render = ask.connect(g, bookmark, args.a, args.b), ask.render_connect
    elif args.question == "recap":
        try:
            answer = ask.recap(g, bookmark, since_chapter=args.since_chapter)
        except ValueError as e:
            raise SystemExit(str(e)) from None
        render = ask.render_recap
    elif args.question == "map":
        answer, render = ask.character_map(g, bookmark), ask.render_map
    else:
        answer, render = ask.search(g, bookmark, args.query, k=args.k), ask.render_search
    print(json.dumps(answer, ensure_ascii=False, indent=1) if args.json else render(answer))


def cmd_qa(args: argparse.Namespace) -> None:
    from bookpal import qa
    from bookpal.query import Graph, SpoilerError

    g = Graph(get_book(args.book))
    try:
        bookmark = g.bookmark(chapter=args.chapter, passage=args.passage)
        r = qa.answer(g, bookmark, args.question, model=args.model, force=args.force)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    except SpoilerError:
        raise SystemExit("The answer was withheld: it cited something past your bookmark.") from None
    print(json.dumps(r, ensure_ascii=False, indent=1) if args.json else qa.render(r, show_facts=args.facts))


def cmd_chat(args: argparse.Namespace) -> None:
    from bookpal import agent
    from bookpal.query import Graph, SpoilerError

    book = get_book(args.book)
    g = Graph(book)
    try:
        bookmark = g.bookmark(chapter=args.chapter, passage=args.passage)
        show = args.lookups and not args.json
        reply = agent.run(book, bookmark, args.question, model=args.model, backend=args.backend,
                          on_graph=lambda fn: fn(g),
                          on_event=lambda e: show and e["type"] == "tool" and print(f"  · {e['label']}", flush=True),
                          label=lambda name, a: agent.label(g, bookmark, name, a))
        r = agent.finish(g, bookmark, reply)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    except SpoilerError:
        raise SystemExit("The answer was withheld: it cited something past your bookmark.") from None
    print(json.dumps({**r, "tools": reply["tools"]}, ensure_ascii=False, indent=1) if args.json else agent.render(r))


def cmd_serve(args: argparse.Namespace) -> None:
    from bookpal import serve

    serve.run(get_book(args.book) if args.book else None, model=args.model, port=args.port, build=not args.no_build,
              rebuild=args.rebuild, backend=args.backend, public_hosts=args.public_host)


def cmd_spoiler(args: argparse.Namespace) -> None:
    from bookpal import spoiler

    book = get_book(args.book)
    tag = spoiler.file_tag(args.model, args.backend)   # names the run's files; claude -p runs keep their old names
    if args.set == "combined" and args.action != "report":
        raise SystemExit("--set combined only makes a report: it joins the tuning and reported runs")
    if args.action == "run":
        spoiler.run(book, args.set, jobs=args.jobs, model=args.model, backend=args.backend,
                    stop_at_usage=args.stop_at_usage)
        print(spoiler.report(book, args.set, model=tag).split("## Leaks")[0])
    elif args.action == "review":
        print(spoiler.render_pending(book, args.set, model=tag))
    elif args.set == "combined":
        print(spoiler.combine(book, model=tag))
    else:
        print(spoiler.report(book, args.set, model=tag))


def cmd_mcp(args: argparse.Namespace) -> None:
    from bookpal import mcp_server

    mcp_server.run(get_book(args.book), chapter=args.chapter, passage=args.passage)


BUILD_BACKEND_HELP = ("claude: build with claude -p on your Claude plan (default, or BOOKPAL_BACKEND); "
                      "openrouter: build with Claude on OpenRouter, paid per token (OPENROUTER_API_KEY)")


def main() -> None:
    parser = argparse.ArgumentParser(prog="bookpal")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add", help="add your own book (a DRM-free EPUB or .txt) and build it with Haiku "
                       "(on your Claude plan, or on OpenRouter with --backend openrouter)")
    p.add_argument("file")
    p.add_argument("--title", help="the book's title (default: from the file)")
    p.add_argument("--author", help="the author (default: from the file)")
    p.add_argument("--slug", help="the folder name under books/ (default: from the title)")
    p.add_argument("--sections", help="the sections that are the story, e.g. 3-20,22 (default: the ones marked ✓)")
    p.add_argument("--yes", action="store_true", help="use the sections marked ✓ without asking")
    p.add_argument("--model", default="haiku", help="model for extraction and checking (default: haiku)")
    p.add_argument("--no-build", action="store_true", help="only import; build later with `bookpal build`")
    p.add_argument("--backend", choices=["claude", "openrouter"], default=None, help=BUILD_BACKEND_HELP)
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("choose", help="show an added book's sections, or change which are the story")
    p.add_argument("book")
    p.add_argument("--sections", help="the sections that are the story, e.g. 3-20,22")
    p.set_defaults(func=cmd_choose)

    p = sub.add_parser("build", help="run every stage of a book that is not done yet (resumes a stopped build)")
    p.add_argument("book")
    p.add_argument("--no-calls", action="store_true", help="never call the model: fail if any chapter has no "
                   "saved result (checks that a rebuild costs nothing)")
    p.add_argument("--backend", choices=["claude", "openrouter"], default=None, help=BUILD_BACKEND_HELP)
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("books", help="list the books and where each one's build is")
    p.set_defaults(func=cmd_books)

    p = sub.add_parser("ingest", help="fetch, split and embed a book")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    p.add_argument("--steps", help=f"comma-separated subset of {','.join(STEPS)}")
    p.add_argument("--refetch", action="store_true", help="download again even if the raw file exists")
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("search", help="spoiler-safe passage search (passages at or before the bookmark)")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    p.add_argument("query")
    p.add_argument("--bookmark", type=int, help="passage order the reader has reached (default: the whole book)")
    p.add_argument("-k", type=int, default=3)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("extract", help="extract the graph chapter by chapter with claude -p (uses your Claude plan)")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    p.add_argument("--model", required=True, help="claude -p model alias or id, e.g. haiku, sonnet, opus")
    p.add_argument("--chapters", required=True, help="e.g. 1-3 or 1,2,5")
    p.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--force", action="store_true", help="call again even when a cached output matches")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("verify", help="check every extracted item against its chapter; correct or drop it")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    p.add_argument("run", help="run folder under books/<book>/extracted/, e.g. haiku")
    p.add_argument("--model", help="verifier model (default: the extraction model)")
    p.add_argument("--chapters", help="verify only these chapters and report (no verified registry is written)")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("load", help="build book.rl and graph.json from the verified registry")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    p.add_argument("run", help="run folder under books/<book>/extracted/, e.g. haiku")
    p.set_defaults(func=cmd_load)

    p = sub.add_parser("review", help="score extraction runs against the book's checks.json")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    p.add_argument("runs", nargs="+", help="run folder names under books/<book>/extracted/, e.g. haiku sonnet-medium; "
                   "add @verified to score the verified registry")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("ask", help="spoiler-safe answers from the graph, up to your bookmark (no LLM)")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    questions = p.add_subparsers(dest="question", required=True)
    common = argparse.ArgumentParser(add_help=False)
    where = common.add_mutually_exclusive_group(required=True)
    where.add_argument("--chapter", type=int, help="bookmark at the end of this chapter")
    where.add_argument("--passage", type=int, help="bookmark at this passage (1 to the last passage)")
    common.add_argument("--json", action="store_true", help="print the answer as JSON")
    q = questions.add_parser("who-is", parents=[common], help="who someone (or something) is, so far")
    q.add_argument("name")
    q.add_argument("--all", action="store_true", help="list every fact, not only the first and latest")
    q = questions.add_parser("connect", parents=[common], help="how two people are connected, with a quote per step")
    q.add_argument("a")
    q.add_argument("b")
    q = questions.add_parser("recap", parents=[common], help="what happened, chapter by chapter, up to the bookmark")
    q.add_argument("--since-chapter", type=int, help="start of the recap (default: the bookmark's chapter)")
    questions.add_parser("map", parents=[common], help="the characters and their relationships so far")
    q = questions.add_parser("search", parents=[common], help="passages closest in meaning, up to the bookmark")
    q.add_argument("query")
    q.add_argument("-k", type=positive_int, default=3, help="how many passages (default 3)")
    p.set_defaults(func=cmd_ask)

    p = sub.add_parser("qa", help="answer a question in plain words from graph facts only, up to your bookmark "
                       "(one claude -p call; uses your Claude plan)")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    p.add_argument("question")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--chapter", type=int, help="bookmark at the end of this chapter")
    where.add_argument("--passage", type=int, help="bookmark at this passage (1 to the last passage)")
    p.add_argument("--model", default="haiku", help="claude -p model alias or id (default: haiku)")
    p.add_argument("--facts", action="store_true", help="also print the facts the model was given")
    p.add_argument("--json", action="store_true", help="print the answer, facts and usage as JSON")
    p.add_argument("--force", action="store_true", help="ask the model again even if the answer is cached")
    p.set_defaults(func=cmd_qa)

    p = sub.add_parser("chat", help="ask the agent: it looks things up with the gated tools, then answers "
                       "(claude -p on your Claude plan)")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    p.add_argument("question")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--chapter", type=int, help="bookmark at the end of this chapter")
    where.add_argument("--passage", type=int, help="bookmark at this passage (1 to the last passage)")
    p.add_argument("--model", default="haiku", help="claude -p model alias or id (default: haiku)")
    p.add_argument("--backend", choices=["claude", "openrouter"], default=None,
                   help="claude: claude -p on your Claude plan (default, or BOOKPAL_BACKEND); "
                        "openrouter: Claude on OpenRouter (OPENROUTER_API_KEY)")
    p.add_argument("--lookups", action="store_true", help="print each lookup as it happens")
    p.add_argument("--json", action="store_true", help="print the answer, cards, lookups and usage as JSON")
    p.set_defaults(func=cmd_chat)

    p = sub.add_parser("serve", help="the library, the viewer and its chat on http://localhost (chat answers and "
                       "added books use claude -p on your Claude plan)")
    p.add_argument("book", nargs="?", help="open this book first (default: the library)")
    p.add_argument("--model", default="haiku", help="claude -p model for the chat (default: haiku)")
    p.add_argument("--backend", choices=["claude", "openrouter"], default=None,
                   help="chat backend: claude (claude -p on your plan; default, or BOOKPAL_BACKEND) or "
                        "openrouter (OPENROUTER_API_KEY)")
    p.add_argument("--public-host", action="append", metavar="HOST",
                   help="serve a public, read-only copy of the book named, which also answers requests to this "
                        "host name (repeatable). Needs a proxy in front; BOOKPAL_ACCESS_CODE sets the chat's code")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--rebuild", action="store_true", help="build the viewer even if it looks up to date")
    p.add_argument("--no-build", action="store_true", help="serve viewer/dist as it is")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("spoiler", help="the spoiler test: a plain LLM vs bookpal qa on the same questions "
                       "(uses your Claude plan: Haiku answers, Sonnet judge)")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    p.add_argument("action", choices=["run", "review", "report"])
    p.add_argument("--set", required=True, choices=["tuning", "reported", "combined"])
    p.add_argument("--model", default="haiku", help="the model answering for BOTH systems (default haiku; "
                   "sonnet for the final run). The judge is always sonnet")
    p.add_argument("--backend", choices=["claude", "openrouter"], default="claude",
                   help="claude: every call through claude -p on your plan (default); openrouter: every call on "
                        "OpenRouter, into files and cache entries of its own")
    p.add_argument("--jobs", type=positive_int, default=4, help="model calls at a time (default 4)")
    p.add_argument("--stop-at-usage", type=float, metavar="PERCENT",
                   help="claude backend: make no new calls once the plan's 5-hour usage reaches PERCENT; the "
                        "cases finished so far are kept as a partial result, and a later run continues from the cache")
    p.set_defaults(func=cmd_spoiler)

    p = sub.add_parser("mcp", help="bookmark-gated MCP server over stdio: an agent that cannot spoil the book")
    p.add_argument("book", help="the book's folder name under books/, e.g. hound")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--chapter", type=int, help="bookmark at the end of this chapter")
    where.add_argument("--passage", type=int, help="bookmark at this passage (1 to the last passage)")
    p.set_defaults(func=cmd_mcp)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
