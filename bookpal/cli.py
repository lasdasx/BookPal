"""bookpal command line.

  bookpal ingest hound                    run fetch, split and embed
  bookpal ingest hound --steps split      run only some stages
  bookpal search hound "the missing boot" --bookmark 120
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

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
