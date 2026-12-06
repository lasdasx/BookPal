"""Answers from the Python query layer (bookpal ask --json) over a grid of bookmarks and questions, printed
as JSON for test/parity.test.js, which asks the viewer's JS port the same questions and compares.

    uv run python viewer/test/python_answers.py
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
         ("Laura Lyons", "Stapleton"), ("Mortimer", "Barrymore"), ("Holmes", "Laura Lyons"), ("Stapleton", "Rodger Baskerville")]
EXTRA_BOOKMARKS = [5, 97, 201, 202, 247, 248, 308, 309, 321, 322]


def main():
    g = Graph(get_book("hound"))
    bookmarks = sorted({c["last_passage"] for c in g.chapters} | set(EXTRA_BOOKMARKS))
    out = {"bookmarks": bookmarks, "names": NAMES, "pairs": PAIRS, "answers": {}}
    for b in bookmarks:
        out["answers"][b] = {
            "map": ask.character_map(g, b),
            "recap": ask.recap(g, b),
            "recap_all": ask.recap(g, b, since_chapter=1),
            "who_is": {n: ask.who_is(g, b, n) for n in NAMES},
            "connect": [ask.connect(g, b, x, y) for x, y in PAIRS],
        }
    json.dump(out, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
