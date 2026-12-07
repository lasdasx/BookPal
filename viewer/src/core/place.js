// How the page names a passage. The graph and the chat count passages through the whole book (1-341); a reader
// thinks in chapters, so everywhere the page shows a place it is the chapter and the passage within it:
// "ch 4 · 7/24".

/** {chapter, title, k, of, label} for the passage at `order`. */
export function placeOf(chapters, order) {
  const c = chapters.find((c) => c.first_passage <= order && order <= c.last_passage);
  if (!c) return { chapter: null, title: "", k: order, of: null, label: `passage ${order}` };
  const k = order - c.first_passage + 1, of = c.last_passage - c.first_passage + 1;
  return { chapter: c.n, title: c.title, k, of, label: `ch ${c.n} · ${k}/${of}` };
}

/** The last words of a passage's text, about `words` of them, cut at a sentence start when one is near. */
export function closingWords(text, sentences, words = 22) {
  const all = sentences.filter(Boolean);
  let tail = all.length ? all[all.length - 1] : text.trim();
  // A short last sentence ("“Yes.”") says little on its own: take the one before it too.
  if (all.length > 1 && tail.split(/\s+/).length < 8) tail = `${all[all.length - 2]} ${tail}`;
  const w = tail.split(/\s+/);
  return w.length <= words ? tail : `…${w.slice(-words).join(" ")}`;
}
