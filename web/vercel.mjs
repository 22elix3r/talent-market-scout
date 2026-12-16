// Serve the static export and keep the browser on one origin for cookies and CSRF.
const backend = process.env.SCOUT_API_ORIGIN;
if (!backend || !/^https:\/\/[a-z0-9-]+\.onrender\.com$/.test(backend)) {
  throw new Error("Set SCOUT_API_ORIGIN to the HTTPS Render origin without a trailing slash.");
}

const paths = ["/api/:path*", "/r/:token", "/healthz", "/readyz"];
export const config = {
  framework: null,
  cleanUrls: true,
  buildCommand: "pnpm build",
  outputDirectory: "out",
  rewrites: paths.map((source) => ({ source, destination: backend + source })),
  headers: [
    ...paths.map((source) => ({
      source,
      headers: [{ key: "Cache-Control", value: "private, no-store" }],
    })),
    {
      source: "/(.*)",
      headers: [
        {
          key: "Content-Security-Policy",
          value: "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "X-Robots-Tag", value: "noindex, nofollow" },
      ],
    },
  ],
};
