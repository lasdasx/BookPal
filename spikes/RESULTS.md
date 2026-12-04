# Relate spike results (Dec 4, 2026, Relate 1.5.0)

A toy *Hound* graph (Stapleton, Beryl, Vandeleur, Sir Charles, Sir Henry, 4 passages, 1 fact) with
`revealed_at` / `superseded_at` on every relationship, tested in Python, in the WebAssembly build
(under Node, the same `.wasm` the browser runs) and through Relate's MCP server.

| # | Check | Result |
|---|---|---|
| 1 | Create a `.rl` file from Python, close, reopen read-only | PASS: a real single file (127 KB for the toy graph) |
| 2 | List properties (`'Miss Stapleton' IN c.aliases`) | PASS |
| 3 | Bookmark gate on relationship properties, incl. `superseded_at IS NULL OR > $b` | PASS: at 200 Beryl is a sister; at 400 a wife, and the sister link is gone |
| 4 | `shortestPath` with the gate on every hop | PASS: the gate is applied *during* the search (at 200 it finds the longer path via Sir Henry, because the direct "nephew of" link is not revealed yet) |
| 5 | Variable-length path fallback | PASS |
| 6 | Fact → evidence passage (the path proof) | PASS |
| 7 | 384-d vectors: `vector($list, 384, FLOAT32)`, `vector.similarity.cosine()`, gated by `p.order <= $b` | PASS |
| 8 | `CREATE VECTOR INDEX` | PASS (brute force is fast enough anyway at ~400 passages) |
| W1–W4 | Same graph, loaded from Relate's JSON snapshot, and the same gated queries in `@relate/relate-wasm` | PASS |
| W5 | Load time in WASM at book scale | 3k nodes / 6k rels: ~1.0 s load, gated path 15 ms, vector top-5 15 ms, 176 MB. 10k / 20k: 2.4 s |
| M1 | `relate serve --mcp stdio --read-only` | PASS: tools `read_cypher` and `get_schema`; gated queries work; writes rejected |

## Decisions that follow

1. **The browser cannot open `book.rl` directly.** The WASM build has only in-memory databases and
   `opfs://name` (a folder of 64 slot files in browser storage), and no way to load bytes. The `.rl`
   file, a Python directory store (Parquet + WAL) and an OPFS store are three different formats.
   **So:** `book.rl` stays the committed store (Python, terminal tool, MCP). The build also runs
   Relate's own export, `relate clone book.rl DIR --to-snapshot-format json`, and commits the
   resulting `graph.json` (Relate's snapshot format: nodes, relationships, indexes; vectors tagged as
   `{"__type": "vector", ...}`). The viewer loads `graph.json` into an in-memory `RelateDb` and runs the
   **same Cypher queries in real Relate**. About 1 s at *Hound* size. `spikes/wasm/check.mjs` is the
   working loader (indexed `:N {_k}` key, `UNWIND` batches of 500). No exporter of our own is needed.
   (`--mode cypher` is not a dump: it prints only plain values, not nodes or relationships.)
2. **The schema works as planned**, with `superseded_at` added. No query in the plan needs a workaround.
3. **The "can't spoil" MCP server must be ours.** Relate's built-in MCP offers raw `read_cypher`, so an
   agent could query past the bookmark. BookPal's MCP exposes only bookmark-gated tools (who-is,
   how-connected, recap, search) and takes the bookmark from the session, not from the model.
   Relate's own server stays useful for debugging and for the README ("inspect the graph yourself").

## How to rerun

```sh
uv run python spikes/relate_spike.py                                   # Python checks, writes spikes/out/toy.rl
.tools/relate clone spikes/out/toy.rl spikes/out/clone-json --to-snapshot-format json
(cd spikes/wasm && npm install) && node spikes/wasm/check.mjs spikes/out/clone-json/graph.json
node spikes/wasm/check.mjs --scale 3000                                # load-time benchmark
uv run python spikes/mcp_check.py .tools/relate spikes/out/toy.rl      # needs the relate binary in .tools/
```

The `relate` binary is the v1.5.0 `relate-linux-amd64` release asset, checked against the sha256 in the
release's `assets.json`, kept in `.tools/` (not committed).
