import type { NextConfig } from "next";

// A static export: `npm run build` writes plain HTML, CSS and JS to out/, which can be
// served from S3 + CloudFront. The scan API lives elsewhere (NEXT_PUBLIC_API_URL).
const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
};

export default nextConfig;
