import type { NextConfig } from "next";

// Pages call /api/backend/*, a server-side proxy that adds the X-API-Key and
// forwards to BACKEND_URL. The browser never sees the API key.
const nextConfig: NextConfig = {
  // "standalone" is set only in the Dockerfile (NEXT_OUTPUT=standalone).
  // Vercel uses its own build pipeline, so leave output unset by default.
  ...(process.env.NEXT_OUTPUT === "standalone" ? { output: "standalone" as const } : {}),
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
