import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The viewer reads two files from the rest of the repo: bookpal/queries.cypher (the Cypher shared with Python)
// and books/<slug>/graph.json (Relate's snapshot of book.rl). So Vite may serve the parent folder.
export default defineConfig({
  plugins: [react()],
  server: { fs: { allow: [".."] } },
  worker: { format: "es" },
});
