import type { NextConfig } from "next";

// Pages call /api/backend/*, a server-side proxy that adds the X-API-Key and
// forwards to BACKEND_URL. The browser never sees the API key.
const nextConfig: NextConfig = {
  // Self-contained server in .next/standalone, used by the Docker image (Chunk 12).
  output: "standalone",
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
