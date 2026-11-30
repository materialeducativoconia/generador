import type { MetadataRoute } from 'next'
import { get, SITE_URL } from '@/lib/api'
import { SUBJECTS } from '@/lib/format'

export const revalidate = 3600

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const data = await get<{ shops: string[]; products: { handle: string; slug: string; updated_at: string }[] }>('/sitemap', 3600)
    .catch(() => ({ shops: [], products: [] }))
  return [
    { url: SITE_URL, changeFrequency: 'daily', priority: 1 },
    { url: `${SITE_URL}/vender`, changeFrequency: 'monthly', priority: 0.8 },
    ...SUBJECTS.map(s => ({ url: `${SITE_URL}/buscar?materia=${encodeURIComponent(s)}`, changeFrequency: 'daily' as const, priority: 0.7 })),
    ...data.shops.map(h => ({ url: `${SITE_URL}/@${h}`, changeFrequency: 'weekly' as const, priority: 0.7 })),
    ...data.products.map(p => ({ url: `${SITE_URL}/@${p.handle}/${p.slug}`, lastModified: p.updated_at, changeFrequency: 'weekly' as const, priority: 0.6 })),
  ]
}
