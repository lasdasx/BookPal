import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The viewer reads bookpal/queries.cypher (the Cypher shared with Python) from the rest of the repo, so Vite may
// serve the parent folder. Books (/books/<slug>/graph.json), the library and the chat come from `bookpal serve`:
// `npm run dev` sends them to it on port 8765; `bookpal serve` alone serves the built viewer.
export default defineConfig({
  plugins: [react()],
  server: { fs: { allow: [".."] }, proxy: { "/api": "http://127.0.0.1:8765", "/books": "http://127.0.0.1:8765" } },
  worker: { format: "es" },
});
