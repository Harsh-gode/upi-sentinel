import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  // The Docker image sets NEXT_STANDALONE=1 to build a small self-contained server
  output: process.env.NEXT_STANDALONE ? "standalone" : undefined,
};

export default nextConfig;
