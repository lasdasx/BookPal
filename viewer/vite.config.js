import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The viewer reads two files from the rest of the repo: bookpal/queries.cypher (the Cypher shared with Python)
// and books/<slug>/graph.json (Relate's snapshot of book.rl). So Vite may serve the parent folder.
// `npm run dev` sends the chat to `bookpal serve` (port 8765); `bookpal serve` alone serves the built viewer.
export default defineConfig({
  plugins: [react()],
  server: { fs: { allow: [".."] }, proxy: { "/api": "http://127.0.0.1:8765" } },
  worker: { format: "es" },
});
