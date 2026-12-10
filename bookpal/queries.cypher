// BookPal's queries, shared by the terminal tool and MCP server (Python) and the browser viewer (Relate WASM).
//
// Each query starts with a "// name: <name>" line and runs until the next one. Other lines starting with
// "//" are comments and are removed before the query runs.
//
// Every query takes $bookmark, the order of the last passage the reader has finished (1..N), and returns
// only what is revealed at or before it: revealed_at <= $bookmark. Every row, and every map inside a row,
// that stands for a revealed thing carries its revealed_at, so the caller can check the gate a second time.
// superseded_at is returned only when the bookmark has passed it; later it would itself be a spoiler.
// An entity in a result is returned as {id, revealed_at}, so the caller's check covers it too.
//
// Identities: (:Entity)-[:SAME_AS]->(:Entity) joins two nodes that turn out to be one person. Queries
// return the nodes and the links; the caller merges each group of linked nodes into one person.


// name: book
// The book's title and author, for headings.
MATCH (b:Book)
RETURN b.slug AS slug, b.title AS title, b.author AS author, b.passages AS passages


// name: chapters
// The book's chapters, for turning a chapter number into a bookmark and a passage into its chapter.
MATCH (c:Chapter)
RETURN c.n AS n, c.title AS title, c.first_passage AS first_passage, c.last_passage AS last_passage
ORDER BY n


// name: cast
// Every entity revealed by the bookmark, with only the names revealed by then.
MATCH (e:Entity)
WHERE e.revealed_at <= $bookmark
RETURN e.id AS id, e.name AS name, e.type AS type, e.revealed_at AS revealed_at,
       [i IN range(0, size(e.aliases) - 1) WHERE e.alias_revealed_at[i] <= $bookmark |
        {name: e.aliases[i], revealed_at: e.alias_revealed_at[i]}] AS aliases
ORDER BY revealed_at, id


// name: identities
// Identity reveals the reader has reached: these two nodes are the same person.
MATCH (a:Entity)-[s:SAME_AS]->(b:Entity)
WHERE s.revealed_at <= $bookmark AND a.revealed_at <= $bookmark AND b.revealed_at <= $bookmark
RETURN {id: a.id, revealed_at: a.revealed_at} AS entity, {id: b.id, revealed_at: b.revealed_at} AS same_as,
       s.revealed_at AS revealed_at, s.passage AS passage
ORDER BY revealed_at, entity.id


// name: find_name
// Entities with a name or alias revealed by the bookmark that matches $name, scored:
//   3  the same text ("Sir Henry" finds "Sir Henry");
//   2  the same apart from a title: "Henry" finds "Sir Henry", and "Mr. Barrymore" finds "Barrymore"
//      unless that person is known by another title ("Miss Stapleton" does not find Mr. Stapleton);
//   1  every word of $name is a word of the name, possessives allowed ("postmaster" finds "the
//      postmaster's son"); small words such as "the" are ignored, and a name of only those matches nothing.
// Case, full stops, commas, brackets and curly apostrophes are ignored. A name revealed after the
// bookmark cannot match, so such a name gets the answer a name not in the book gets.
WITH toLower(trim(replace(replace(replace(replace(replace($name, '.', ''), ',', ''), '(', ''), ')', ''), '’', "'"))) AS q
WITH q, q =~ '(mr|mrs|miss|dr|sir|lady|lord|monsieur|mister|master|madame) .+' AS qt
WITH q, qt, CASE WHEN qt THEN substring(q, size(split(q, ' ')[0]) + 1) ELSE q END AS qb,
     [w IN split(q, ' ') WHERE w <> '' AND NOT w IN ['the', 'of', 'a', 'an', 'and']] AS words
MATCH (e:Entity)
WHERE e.revealed_at <= $bookmark
WITH q, qt, qb, words, e,
     [e.name] + [i IN range(0, size(e.aliases) - 1) WHERE e.alias_revealed_at[i] <= $bookmark | e.aliases[i]] AS names
WITH q, qt, qb, words, e, names, [n IN names | toLower(trim(replace(replace(replace(replace(replace(n, '.', ''), ',', ''), '(', ''), ')', ''), '’', "'")))] AS norms
WITH q, qt, qb, words, e, names, norms, [nn IN norms WHERE nn =~ '(mr|mrs|miss|dr|sir|lady|lord|monsieur|mister|master|madame) .+' | split(nn, ' ')[0]] AS titles
UNWIND range(0, size(names) - 1) AS i
WITH q, qt, qb, words, e, titles, names[i] AS n, norms[i] AS nn
WITH q, qt, qb, words, e, titles, n, nn, nn =~ '(mr|mrs|miss|dr|sir|lady|lord|monsieur|mister|master|madame) .+' AS nt
WITH q, qt, qb, words, e, titles, n, nn, nt,
     CASE WHEN nt THEN substring(nn, size(split(nn, ' ')[0]) + 1) ELSE nn END AS nb
WITH e, n, CASE WHEN nn = q THEN 3
                WHEN NOT qt AND nt AND nb = q THEN 2
                WHEN qt AND NOT nt AND nn = qb AND (size(titles) = 0 OR split(q, ' ')[0] IN titles) THEN 2
                WHEN size(words) > 0
                     AND all(w IN words WHERE any(x IN split(nn, ' ') WHERE x = w OR x = w + "'s")) THEN 1
                ELSE 0 END AS score
WHERE score > 0
WITH e, max(score) AS score, collect(n) AS matched
RETURN e.id AS id, e.name AS name, e.type AS type, e.revealed_at AS revealed_at, score, matched
ORDER BY score DESC, revealed_at, id


// name: facts_about
// Facts about any of the entities $ids, with their evidence passages up to the bookmark and the
// claimant of a claim. Overturned facts are included, marked by superseded_at.
MATCH (f:Fact)-[:ABOUT]->(e:Entity)
WHERE e.id IN $ids AND f.revealed_at <= $bookmark
WITH DISTINCT f
OPTIONAL MATCH (f)-[:CLAIMED_BY]->(c:Entity)
WHERE c.revealed_at <= $bookmark
OPTIONAL MATCH (f)-[:EVIDENCED_BY]->(p:Passage)
WHERE p.order <= $bookmark
WITH f, c, p
ORDER BY p.order
RETURN f.id AS id, f.kind AS kind, f.text AS text, f.revealed_at AS revealed_at,
       CASE WHEN f.superseded_at <= $bookmark THEN f.superseded_at END AS superseded_at,
       CASE WHEN c IS NULL THEN null ELSE {id: c.id, revealed_at: c.revealed_at} END AS claimed_by,
       [o IN collect(p.order) | {revealed_at: o}] AS passages
ORDER BY revealed_at, id


// name: relationships_of
// Relationships between any of the entities $ids and revealed entities, both directions.
// Overturned ones are included, marked by superseded_at.
MATCH (a:Entity)-[r:RELATED_TO]-(o:Entity)
WHERE a.id IN $ids AND r.revealed_at <= $bookmark AND o.revealed_at <= $bookmark
WITH DISTINCT r
RETURN r.id AS id,
       {id: startNode(r).id, revealed_at: startNode(r).revealed_at} AS from,
       {id: endNode(r).id, revealed_at: endNode(r).revealed_at} AS to,
       r.type AS type, r.revealed_at AS revealed_at,
       CASE WHEN r.superseded_at <= $bookmark THEN r.superseded_at END AS superseded_at,
       r.passage AS passage
ORDER BY revealed_at, id


// name: connect_paths
// Paths of relationships and identity links from any of $from_ids to any of $to_ids, shortest first.
// Every hop and every node on the way must be revealed, and no hop may be overturned.
MATCH (a:Entity) WHERE a.id IN $from_ids
MATCH (z:Entity) WHERE z.id IN $to_ids
MATCH p = (a)-[:RELATED_TO|SAME_AS*1..3]-(z)
WHERE all(r IN relationships(p) WHERE r.revealed_at <= $bookmark
                                  AND (r.superseded_at IS NULL OR r.superseded_at > $bookmark))
  AND all(n IN nodes(p) WHERE n.revealed_at <= $bookmark)
RETURN [n IN nodes(p) | {id: n.id, revealed_at: n.revealed_at}] AS nodes,
       [r IN relationships(p) | {link: type(r), type: r.type, from: startNode(r).id, to: endNode(r).id,
                                 revealed_at: r.revealed_at, passage: r.passage}] AS hops,
       length(p) AS length
ORDER BY length
LIMIT 500


// name: connect_facts
// Fallback when no relationship path exists: the shortest chain of facts, each about the entities on
// both sides of it. Every fact on the way must be revealed and not overturned.
MATCH (a:Entity) WHERE a.id IN $from_ids
MATCH (z:Entity) WHERE z.id IN $to_ids
MATCH p = shortestPath((a)-[:ABOUT*..6]-(z))
WHERE all(n IN nodes(p) WHERE n.revealed_at <= $bookmark
                          AND (n.superseded_at IS NULL OR n.superseded_at > $bookmark))
RETURN [n IN nodes(p) | {id: n.id, fact: n.text, revealed_at: n.revealed_at}] AS nodes, length(p) AS length
ORDER BY length
LIMIT 1


// name: fact_entities
// Every entity each of the facts $ids is about, for the viewer's map (a fact joins the people it concerns).
MATCH (f:Fact)-[:ABOUT]->(e:Entity)
WHERE f.id IN $ids AND f.revealed_at <= $bookmark AND e.revealed_at <= $bookmark
RETURN f.id AS fact, f.revealed_at AS revealed_at, {id: e.id, revealed_at: e.revealed_at} AS entity


// name: evidence
// Evidence passages of the facts $ids, up to the bookmark.
MATCH (f:Fact)-[:EVIDENCED_BY]->(p:Passage)
WHERE f.id IN $ids AND p.order <= $bookmark
RETURN f.id AS fact, p.order AS revealed_at, p.chapter AS chapter, p.text AS text
ORDER BY revealed_at


// name: passages
// The passages $ids (P0001 style), up to the bookmark.
MATCH (p:Passage)
WHERE p.id IN $ids AND p.order <= $bookmark
RETURN p.id AS id, p.order AS revealed_at, p.chapter AS chapter, p.text AS text
ORDER BY revealed_at


// name: recap_events
// Events revealed after $since and up to the bookmark.
MATCH (f:Event)
WHERE f.revealed_at > $since AND f.revealed_at <= $bookmark
RETURN f.id AS id, f.text AS text, f.revealed_at AS revealed_at
ORDER BY revealed_at, id


// name: recap_new_characters
// Characters first met after $since and up to the bookmark.
MATCH (e:Character)
WHERE e.revealed_at > $since AND e.revealed_at <= $bookmark
RETURN e.id AS id, e.name AS name, e.revealed_at AS revealed_at
ORDER BY revealed_at, id


// name: recap_new_names
// Names learned after $since for characters met earlier or in the same span ("Stapleton is also Vandeleur").
MATCH (e:Character)
WHERE e.revealed_at <= $bookmark
UNWIND range(0, size(e.aliases) - 1) AS i
WITH e, i
WHERE e.alias_revealed_at[i] > $since AND e.alias_revealed_at[i] <= $bookmark
  AND e.alias_revealed_at[i] > e.revealed_at
RETURN e.id AS id, e.aliases[i] AS alias, e.alias_revealed_at[i] AS revealed_at
ORDER BY revealed_at, id, alias


// name: recap_overturned
// Relationships and facts that the book overturned after $since and up to the bookmark.
MATCH (a:Entity)-[r:RELATED_TO]->(b:Entity)
WHERE r.superseded_at > $since AND r.superseded_at <= $bookmark AND r.revealed_at <= $bookmark
  AND a.revealed_at <= $bookmark AND b.revealed_at <= $bookmark
RETURN 'relationship' AS what, r.id AS id, {id: a.id, revealed_at: a.revealed_at} AS from,
       {id: b.id, revealed_at: b.revealed_at} AS to, r.type AS text,
       r.revealed_at AS revealed_at, r.superseded_at AS superseded_at
UNION
MATCH (f:Fact)
WHERE f.superseded_at > $since AND f.superseded_at <= $bookmark AND f.revealed_at <= $bookmark
RETURN 'fact' AS what, f.id AS id, null AS from, null AS to, f.text AS text,
       f.revealed_at AS revealed_at, f.superseded_at AS superseded_at


// name: map_links
// Relationships in force between characters at the bookmark.
MATCH (a:Character)-[r:RELATED_TO]->(b:Character)
WHERE r.revealed_at <= $bookmark AND (r.superseded_at IS NULL OR r.superseded_at > $bookmark)
  AND a.revealed_at <= $bookmark AND b.revealed_at <= $bookmark
RETURN r.id AS id, {id: a.id, revealed_at: a.revealed_at} AS from, {id: b.id, revealed_at: b.revealed_at} AS to,
       r.type AS type, r.revealed_at AS revealed_at
ORDER BY revealed_at, id


// name: search
// Passages up to the bookmark closest in meaning to the query vector $vector (384 numbers).
MATCH (p:Passage)
WHERE p.order <= $bookmark
WITH p, vector.similarity.cosine(p.embedding, vector($vector, 384, FLOAT32)) AS score
RETURN p.id AS id, p.order AS revealed_at, p.chapter AS chapter, p.text AS text, score
ORDER BY score DESC
LIMIT $k


// name: keyword_search
// Passages up to the bookmark that contain every one of $words (lower case, straight apostrophes),
// the most occurrences first. A plain text search, for the browser viewer, which has no embedding model.
MATCH (p:Passage)
WHERE p.order <= $bookmark AND size($words) > 0
WITH p, replace(toLower(p.text), '’', "'") AS t
WHERE all(w IN $words WHERE t CONTAINS w)
RETURN p.id AS id, p.order AS revealed_at, p.chapter AS chapter, p.text AS text,
       reduce(n = 0, w IN $words | n + size(split(t, w)) - 1) AS hits
ORDER BY hits DESC, revealed_at
LIMIT $k
