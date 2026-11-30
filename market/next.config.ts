import type { NextConfig } from 'next'

const API_URL = process.env.API_URL ?? 'http://localhost:8000'

const config: NextConfig = {
  // market.jelyx.app/@ana and /@ana/<producto> are the links teachers share; the routes live under /tienda.
  async rewrites() {
    return [
      { source: '/@:handle', destination: '/tienda/:handle' },
      { source: '/@:handle/:slug', destination: '/tienda/:handle/:slug' },
      { source: '/api/:path*', destination: `${API_URL}/api/:path*` },
    ]
  },
  images: { remotePatterns: [{ protocol: 'https', hostname: '*.supabase.co' }] },
  poweredByHeader: false,
}

export default config
