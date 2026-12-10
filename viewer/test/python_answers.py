"""Answers from the Python query layer (bookpal ask --json) over a grid of bookmarks and questions, printed
as JSON for test/parity.test.js, which asks the viewer's JS port the same questions and compares.

    uv run python viewer/test/python_answers.py             # everything
    uv run python viewer/test/python_answers.py --vectors   # only the search queries' embeddings

Meaning search: Python embeds the SEARCHES queries (fastembed) and the JS port gets the same vectors, so the
parity test checks the search query and answer; test/embed.test.js checks the browser's model against them.
"""

import json
import sys

from bookpal import ask
from bookpal.books import get_book
from bookpal.query import Graph

NAMES = ["Holmes", "Watson", "Stapleton", "Miss Stapleton", "Mrs. Stapleton", "Beryl", "Vandeleur", "the stranger",
         "Henry", "Sir Charles", "Barrymore", "Selden", "Laura Lyons", "Mortimer", "Rodger Baskerville", "Frankland",
         "the postmaster", "John", "Lestrade", "Nobody Atall"]
PAIRS = [("Stapleton", "Sir Charles"), ("Holmes", "the stranger"), ("Beryl", "Henry"), ("Watson", "Selden"),
         ("Laura Lyons", "Stapleton"), ("Mortimer", "Barrymore"), ("Holmes", "Laura Lyons"), ("Stapleton", "Rodger Baskerville"),
         ("John Clayton", "Dr. Watson")]
SEARCHES = ["who is watching Sir Henry?", "the hound on the moor", "a missing boot", "the escaped convict",
            "a man with a black beard", "the legend of Hugo Baskerville", "how did Sir Charles die",
            "lights on the moor at night", "the woman who warned Sir Henry", "footprints of a gigantic hound",
            "Vandeleur"]
EXTRA_BOOKMARKS = [5, 97, 201, 202, 247, 248, 308, 309, 321, 322]


def vectors() -> dict[str, list[float]]:
    from bookpal.ingest import embed

    m = embed.model()
    return {q: embed.embed_query(m, q).tolist() for q in SEARCHES}


def main():
    if "--vectors" in sys.argv[1:]:
        json.dump({"searches": SEARCHES, "vectors": vectors()}, sys.stdout)
        return
    g = Graph(get_book("hound"))
    vecs = vectors()
    bookmarks = sorted({c["last_passage"] for c in g.chapters} | set(EXTRA_BOOKMARKS))
    out = {"bookmarks": bookmarks, "names": NAMES, "pairs": PAIRS, "searches": SEARCHES, "vectors": vecs,
           "answers": {}}
    for b in bookmarks:
        out["answers"][b] = {
            "map": ask.character_map(g, b),
            "recap": ask.recap(g, b),
            "recap_all": ask.recap(g, b, since_chapter=1),
            "who_is": {n: ask.who_is(g, b, n) for n in NAMES},
            "connect": [ask.connect(g, b, x, y) for x, y in PAIRS],
            "search": [ask.search(g, b, q, k=5, vector=vecs[q]) for q in SEARCHES],
        }
    json.dump(out, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
