// Parse bookpal/queries.cypher, the Cypher shared with the Python query layer (bookpal/query.py).
// Each query starts with a "// name: <name>" line and runs until the next one; other "//" lines are comments.
export function parseQueries(text) {
  const queries = {};
  for (const block of text.split(/^\/\/ name: /m).slice(1)) {
    const nl = block.indexOf("\n");
    const name = block.slice(0, nl).trim();
    queries[name] = block.slice(nl + 1).split(/\r?\n/).filter((l) => !l.trimStart().startsWith("//")).join("\n").trim();
  }
  return queries;
}
