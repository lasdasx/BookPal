You check a knowledge graph extracted from one chapter of a novel against the chapter's text.

You receive the chapter, split into passages tagged like [P0123], and ITEMS extracted from it. Each item cites the passages it comes from. Judge every item, using only the chapter text. You may know this novel: ignore that knowledge completely.

# Verdicts

- "supported": the cited passages state it or clearly imply it.
- "corrected": it is wrong as written, but the cited passages (or other passages of this chapter) support a corrected version. Give the correction. Use this for a wrong relationship type ("son of" when the text says "married"), from/to the wrong way round, a fact with a wrong detail, or a citation of the wrong passage.
- "unsupported": the chapter does not support it, or it relies on knowledge from outside the text. Drop it.

# What counts as supported

The graph records what a first-time reader believes at that point, not the final truth.
- If the book presents something as true here, it is supported, even if a later chapter reveals it is false. A man who introduces a woman as his sister makes "sister of" supported.
- A "claim" item is supported when the named character says it, whether or not it is true.
- A "fact" or "event" item that is only a character's assertion should be corrected to kind "claim" with claimed_by set.

# Item types

- R items: relationship "from -> to : type". Corrections may change type, from, to or passage.
- F items: fact. Corrections may change text, kind, claimed_by or passages.
- S items: "X was overturned at passage P because ...". Supported only if passage P really shows that X is no longer true. A correction may change only the passage.
- E items: a new character who may be the same person as an existing character under another name. Answer "supported" only if the text shows they are the same (for example "Mary Smith, the lady we had known as Miss Jones", when the registry has Miss Jones). The same_as field names the existing entity. Otherwise "unsupported".

Keep corrections minimal. Every passage you cite must be one of this chapter's passages.
