// Which embedding model meaning search uses, kept apart from embed.js so the page can name it without loading
// transformers.js (only the worker loads that, and only when the Search panel opens).
export const MODEL = "Xenova/bge-small-en-v1.5";
export const DTYPE = "q8";
export const MODEL_MB = 34;
