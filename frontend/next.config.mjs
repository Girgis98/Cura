/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  reactStrictMode: true,
  distDir: process.env.NEXT_DIST_DIR || ".next",
  async redirects() {
    return [
      {
        source: "/my-knowledge-bases",
        destination: "/knowledge-bases?filter=mine",
        permanent: false
      }
    ];
  }
};

export default nextConfig;
