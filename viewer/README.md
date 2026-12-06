# BookPal viewer

The browser side of BookPal: set a bookmark, and see the character map, who-is, connections with a quote
per step, a recap and a text search, all limited to what the book has said up to the bookmark.

```sh
cd viewer
npm install
npm run dev      # http://localhost:5173
npm test         # needs uv: compares the JS answers with Python's
```

How it works:

- **Relate in the browser.** A Web Worker loads Relate's WebAssembly build and fills an in-memory database
  from `books/hound/graph.json` (Relate's own JSON snapshot of `book.rl`) in about a second.
- **The same queries.** It runs `bookpal/queries.cypher`, the file the terminal tool and the MCP server use.
  `src/core/` ports the Python that sits around those queries (`bookpal/query.py`: identity merging and the
  second gate; `bookpal/ask.py`: who-is, connect, recap, map, quote picking).
- **Checked against Python.** `test/parity.test.js` asks the JS port and `bookpal ask` the same questions at
  every chapter end and around each reveal, and requires identical answers.
- **A reading aid, not a lock.** The whole graph is sent to the browser, so someone who opens `graph.json`
  can read ahead. The gate keeps the page itself free of spoilers: unread chapters show no titles, and every
  answer is checked for anything revealed past the bookmark before it is shown.

Search here is plain keyword search over passages up to the bookmark (`keyword_search` in the shared
queries). Searching by meaning stays in `bookpal search` and the MCP server for now: the browser would need
the embedding model.
