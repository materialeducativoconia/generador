export type Currency = 'mxn' | 'eur' | 'usd'

export type ShopCard = { handle: string; name: string; accent: Accent; country: string; avatar_url: string | null; bio?: string }

export type Accent = 'violet' | 'coral' | 'mint' | 'sky' | 'sun' | 'rose'

export type Product = {
  id: string
  slug: string
  title: string
  price_cents: number
  currency: Currency
  grades: string[]
  subjects: string[]
  resource_type: string
  page_count: number | null
  format: string
  sales_count: number
  cover_url: string | null
  shop?: ShopCard
  description?: string
  language?: string
  previews?: (string | null)[]
  published_at?: string | null
  updated_at?: string
}

export type Shop = ShopCard & {
  bio: string
  subjects: string[]
  links: Record<string, string>
  since: string
  sales: number
  products: number
}

export type Estimate = { price_cents: number; platform_cents: number; stripe_cents: number; seller_cents: number; currency: Currency }

export type MyProduct = Product & {
  status: 'uploading' | 'processing' | 'draft' | 'published' | 'held' | 'removed'
  review: { verdict: 'ok' | 'hold'; reasons: string[] } | null
  suggested_price_cents: number | null
  file_name: string
  file_size: number
  estimate: Estimate
  url: string
}

export type MyShop = {
  id: string
  handle: string
  name: string
  bio: string
  country: string
  currency: Currency
  subjects: string[]
  accent: Accent
  links: Record<string, string>
  avatar_url: string | null
  payouts_enabled: boolean
  details_submitted: boolean
  has_stripe: boolean
  price_presets: number[]
}

export type Me = {
  profile: { email: string; name: string | null; avatar_url: string | null; staff: boolean }
  shop: MyShop | null
  stats: { products: number; published: number; sales: number; free_downloads: number; earned_cents: number; owed_cents: number } | null
  suggested_handle: string | null
}
