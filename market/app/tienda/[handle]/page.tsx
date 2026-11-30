import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import { Avatar } from '@/components/Avatar'
import { ProductGrid } from '@/components/ProductCard'
import { Share } from '@/components/Share'
import { get, NotFound, SITE_URL } from '@/lib/api'
import { COUNTRIES, FLAG } from '@/lib/format'
import type { Product, Shop } from '@/lib/types'

type Data = { shop: Shop; products: Product[] }

async function load(handle: string): Promise<Data> {
  try {
    return await get<Data>(`/shops/${encodeURIComponent(handle)}`)
  } catch (e) {
    if (e instanceof NotFound) notFound()
    throw e
  }
}

export async function generateMetadata({ params }: { params: Promise<{ handle: string }> }): Promise<Metadata> {
  const { shop, products } = await load((await params).handle)
  const description = shop.bio || `Material educativo de ${shop.name}: ${products.length} recursos para descargar.`
  const image = products[0]?.cover_url ?? shop.avatar_url
  return {
    title: `${shop.name} (@${shop.handle})`,
    description,
    alternates: { canonical: `/@${shop.handle}` },
    openGraph: { title: `${shop.name} en Jelyx Market`, description, url: `${SITE_URL}/@${shop.handle}`, images: image ? [image] : [] },
  }
}

const LINK_LABEL: Record<string, string> = { instagram: 'Instagram', tiktok: 'TikTok', facebook: 'Facebook', web: 'Sitio web' }

function linkHref(kind: string, value: string) {
  if (value.startsWith('http')) return value
  const user = value.replace(/^@/, '')
  return { instagram: `https://instagram.com/${user}`, tiktok: `https://tiktok.com/@${user}`, facebook: `https://facebook.com/${user}` }[kind] ?? `https://${value}`
}

export default async function ShopPage({ params }: { params: Promise<{ handle: string }> }) {
  const { shop, products } = await load((await params).handle)
  const subjects = shop.subjects.length ? shop.subjects : [...new Set(products.flatMap(p => p.subjects))].slice(0, 4)
  return (
    <div data-accent={shop.accent}>
      <div className="banner" />
      <div className="wrap shop-head">
        <Avatar name={shop.name} url={shop.avatar_url} />
        <h1 className="shop-name">{shop.name}</h1>
        {shop.bio && <p className="shop-bio">{shop.bio}</p>}
        <div className="chips">
          {COUNTRIES[shop.country] && <span className="chip soft">{FLAG[shop.country]} {COUNTRIES[shop.country]}</span>}
          {subjects.map(s => <span key={s} className="chip soft">{s}</span>)}
        </div>
        <div className="stats">
          <span><b>{shop.products}</b> {shop.products === 1 ? 'recurso' : 'recursos'}</span>
          {shop.sales > 0 && <span><b>{shop.sales}</b> {shop.sales === 1 ? 'descarga' : 'descargas'}</span>}
        </div>
        <div className="shop-actions">
          <Share url={`/@${shop.handle}`} title={`${shop.name} en Jelyx Market`} label="Compartir tienda" className="btn primary" />
          {Object.entries(shop.links ?? {}).map(([k, v]) => (
            <a key={k} className="btn" href={linkHref(k, v)} target="_blank" rel="noopener noreferrer nofollow">{LINK_LABEL[k] ?? k}</a>
          ))}
        </div>
      </div>
      <div className="wrap section" style={{ marginTop: 36 }}>
        <ProductGrid products={products} showShop={false} empty="Esta tienda aún no publica material." />
      </div>
    </div>
  )
}
