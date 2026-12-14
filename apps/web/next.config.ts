import type { NextConfig } from "next"

const nextConfig: NextConfig = {
  reactStrictMode: true,
  async headers() {
    const launchId = process.env.AGENTHUB_DESKTOP_LAUNCH_ID
    return launchId ? [{ source: "/:path*", headers: [{ key: "X-AgentHub-Launch-Id", value: launchId }] }] : []
  },
}

export default nextConfig
