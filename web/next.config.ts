import type { NextConfig } from "next";

// The Excise Returns screens talk to the Python service (`excise serve`).
// Proxying it under this app's own origin keeps one sign-in and no CORS.
const exciseApi = process.env.EXCISE_API_URL ?? "http://127.0.0.1:8000";

// HIDE_WATERMARK=1 serves the plain sourced photo wherever the app would show
// the watermarked one, so the app can be shown (screen recordings, demos)
// without the distributor's logo on every product. It changes only what this
// server displays, never the files or what is published.
const hideWatermark = process.env.HIDE_WATERMARK === "1";

const config: NextConfig = {
  devIndicators: false,
  images: {
    // Stakeholder-supplied override URLs can point anywhere, and the preview
    // is deliberately unprocessed so they get instant confirmation the link
    // resolves. Actual fetching/validation happens in the worker.
    remotePatterns: [{ protocol: "https", hostname: "**" }],
  },
  experimental: {
    // A month of invoices is uploaded in one request through the proxy above.
    middlewareClientMaxBodySize: "100mb",
  },
  async rewrites() {
    return {
      // beforeFiles is checked ahead of public/, so it wins over the real file.
      beforeFiles: hideWatermark
        ? [
            { source: "/images/enhanced/:batch/:file", destination: "/images/library/:batch/:file" },
            { source: "/images/thumb/:batch/:file", destination: "/images/library/:batch/:file" },
          ]
        : [],
      afterFiles: [{ source: "/api/excise/:path*", destination: `${exciseApi}/api/:path*` }],
      fallback: [],
    };
  },
};

export default config;
