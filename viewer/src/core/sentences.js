// A port of bookpal.ingest.split.split_sentences: the same sentence ends, so quotes match the terminal tool.
const ABBREVIATIONS = new Set(["mr", "mrs", "messrs", "dr", "st", "mt", "esq", "rev", "capt", "col", "gen", "no", "vol", "ch"]);
const SENTENCE_END_RE = /[.!?][”’"')\]]*\s+(?=[“‘"'(\[A-Z_—])/g;

export function splitSentences(text) {
  const sentences = [];
  let start = 0;
  for (const m of text.matchAll(SENTENCE_END_RE)) {
    const before = text.slice(start, m.index + 1);
    const words = before.split(/\s+/).filter(Boolean);
    const lastWord = words.length ? words[words.length - 1].replace(/[^A-Za-z.]/g, "") : "";
    const bare = lastWord.replace(/\.+$/, "").toLowerCase();
    // "Mr." "Dr." and initials such as "J." or "M.R.C.S." do not end a sentence.
    if (ABBREVIATIONS.has(bare) || /^([A-Za-z]\.)+$/.test(lastWord || "x")) continue;
    sentences.push(text.slice(start, m.index + m[0].length).trim());
    start = m.index + m[0].length;
  }
  const tail = text.slice(start).trim();
  if (tail) sentences.push(tail);
  return sentences;
}
