// The query side of meaning search: the same model that embedded the passages (BAAI/bge-small-en-v1.5, see
// bookpal/ingest/embed.py), run by transformers.js. The 8-bit build (34 MB, from Hugging Face, cached by the
// browser after the first time) ranks passages as the Python model does: test/embed.test.js checks.
// bge queries take no prefix here, as fastembed's query_embed gives none: CLS pooling, then normalise.
import { env, pipeline } from "@huggingface/transformers";
import { DTYPE, MODEL, MODEL_MB } from "./model.js";

env.allowLocalModels = false;

/** Load the model. `onProgress(fraction)` hears how much of the download is done (0 to 1). */
export async function loadModel(onProgress = () => {}) {
  const files = new Map();
  return pipeline("feature-extraction", MODEL, {
    dtype: DTYPE,
    progress_callback: (e) => {
      if (e.status === "progress" && e.total) {
        files.set(e.file, [e.loaded, e.total]);
        let loaded = 0, total = 0;
        for (const [l, t] of files.values()) { loaded += l; total += t; }
        // Small files (the tokenizer) report first: count against the whole model so the bar never runs back.
        onProgress(Math.min(1, loaded / Math.max(total, MODEL_MB * 1e6)));
      }
    },
  });
}

/** The query's embedding: 384 numbers, normalised. */
export async function embedQuery(extractor, text) {
  const out = await extractor(text, { pooling: "cls", normalize: true });
  return Array.from(out.data);
}
