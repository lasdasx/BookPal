"""bookpal command line.

  bookpal ingest hound                    run fetch, split and embed
  bookpal ingest hound --steps split      run only some stages
  bookpal search hound "the missing boot" --bookmark 120
  bookpal extract hound --model haiku --chapters 1-3
  bookpal verify hound haiku
  bookpal review hound haiku
  bookpal load hound haiku
"""

import argparse

from bookpal.books import CATALOG, get_book

STEPS = ["fetch", "split", "embed"]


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


def main() -> None:
    parser = argparse.ArgumentParser(prog="bookpal")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("ingest", help="fetch, split and embed a book")
    p.add_argument("book", choices=sorted(CATALOG))
    p.add_argument("--steps", help=f"comma-separated subset of {','.join(STEPS)}")
    p.add_argument("--refetch", action="store_true", help="download again even if the raw file exists")
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("search", help="spoiler-safe passage search (passages at or before the bookmark)")
    p.add_argument("book", choices=sorted(CATALOG))
    p.add_argument("query")
    p.add_argument("--bookmark", type=int, help="passage order the reader has reached (default: the whole book)")
    p.add_argument("-k", type=int, default=3)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("extract", help="extract the graph chapter by chapter with claude -p (uses your Claude plan)")
    p.add_argument("book", choices=sorted(CATALOG))
    p.add_argument("--model", required=True, help="claude -p model alias or id, e.g. haiku, sonnet, opus")
    p.add_argument("--chapters", required=True, help="e.g. 1-3 or 1,2,5")
    p.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--force", action="store_true", help="call again even when a cached output matches")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("verify", help="check every extracted item against its chapter; correct or drop it")
    p.add_argument("book", choices=sorted(CATALOG))
    p.add_argument("run", help="run folder under books/<book>/extracted/, e.g. haiku")
    p.add_argument("--model", help="verifier model (default: the extraction model)")
    p.add_argument("--chapters", help="verify only these chapters and report (no verified registry is written)")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("load", help="build book.rl and graph.json from the verified registry")
    p.add_argument("book", choices=sorted(CATALOG))
    p.add_argument("run", help="run folder under books/<book>/extracted/, e.g. haiku")
    p.set_defaults(func=cmd_load)

    p = sub.add_parser("review", help="score extraction runs against the book's checks.json")
    p.add_argument("book", choices=sorted(CATALOG))
    p.add_argument("runs", nargs="+", help="run folder names under books/<book>/extracted/, e.g. haiku sonnet-medium; "
                   "add @verified to score the verified registry")
    p.set_defaults(func=cmd_review)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
