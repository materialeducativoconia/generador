import type { Metadata } from 'next'
import Link from 'next/link'
import { notFound } from 'next/navigation'
import { Avatar } from '@/components/Avatar'
import { Buy } from '@/components/Buy'
import { Gallery } from '@/components/Gallery'
import { ProductGrid } from '@/components/ProductCard'
import { Report } from '@/components/Report'
import { Share } from '@/components/Share'
import { get, NotFound, SITE_URL } from '@/lib/api'
import { money, RESOURCE_LABEL } from '@/lib/format'
import type { Product } from '@/lib/types'

type Data = { product: Product; more: Product[] }
type P = { params: Promise<{ handle: string; slug: string }> }

async function load({ handle, slug }: { handle: string; slug: string }): Promise<Data> {
  try {
    return await get<Data>(`/shops/${encodeURIComponent(handle)}/${encodeURIComponent(slug)}`)
  } catch (e) {
    if (e instanceof NotFound) notFound()
    throw e
  }
}

export async function generateMetadata({ params }: P): Promise<Metadata> {
  const { product } = await load(await params)
  const description = (product.description ?? '').replace(/\s+/g, ' ').slice(0, 155)
  const url = `${SITE_URL}/@${product.shop?.handle}/${product.slug}`
  return {
    title: `${product.title} · ${product.shop?.name}`,
    description,
    alternates: { canonical: `/@${product.shop?.handle}/${product.slug}` },
    openGraph: { type: 'website', title: product.title, description: `${money(product.price_cents, product.currency)} · de ${product.shop?.name}`, url, images: product.cover_url ? [{ url: product.cover_url }] : [] },
  }
}

export default async function ProductPage({ params }: P) {
  const { product, more } = await load(await params)
  const shop = product.shop!
  const images = [product.cover_url, ...(product.previews ?? [])].filter(Boolean) as string[]
  const jsonLd = {
    '@context': 'https://schema.org', '@type': 'Product', name: product.title, description: product.description,
    image: images.slice(0, 3), brand: { '@type': 'Brand', name: shop.name },
    offers: { '@type': 'Offer', price: (product.price_cents / 100).toFixed(2), priceCurrency: product.currency.toUpperCase(), availability: 'https://schema.org/InStock', url: `${SITE_URL}/@${shop.handle}/${product.slug}` },
  }
  return (
    <div data-accent={shop.accent}>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd).replace(/</g, '\\u003c') }} />
      <div className="wrap product">
        <Gallery images={images} title={product.title} />
        <div className="buy"><div className="buy-inner">
          <Link href={`/@${shop.handle}`} className="seller-line">
            <Avatar name={shop.name} url={shop.avatar_url} small />
            <span><b>{shop.name}</b><br /><span className="muted small">Ver su tienda</span></span>
          </Link>
          <h1>{product.title}</h1>
          <div className="chips">
            {product.grades.map(g => <Link key={g} href={`/buscar?grado=${encodeURIComponent(g)}`} className="chip">{g}</Link>)}
            {product.subjects.map(s => <Link key={s} href={`/buscar?materia=${encodeURIComponent(s)}`} className="chip">{s}</Link>)}
          </div>
          <p className="big-price" style={product.price_cents === 0 ? { color: 'var(--ok)' } : undefined}>{money(product.price_cents, product.currency)}</p>
          <Buy productId={product.id} title={product.title} price={product.price_cents} currency={product.currency} />
          <div className="trust">
            <span>Descarga inmediata, sin crear cuenta</span>
            <span>Te llega a tu correo para siempre</span>
            <span>Hecho por {shop.name}{product.sales_count > 2 ? ` · ${product.sales_count} maestras ya lo usan` : ''}</span>
          </div>
          <div className="facts-list">
            <div><small>Tipo</small><b>{RESOURCE_LABEL[product.resource_type] ?? 'Material'}</b></div>
            <div><small>Formato</small><b>{product.format}</b></div>
            {product.page_count ? <div><small>Páginas</small><b>{product.page_count}</b></div> : null}
            <div><small>Idioma</small><b>{{ es: 'Español', en: 'Inglés', pt: 'Portugués', ca: 'Catalán' }[product.language ?? 'es'] ?? 'Español'}</b></div>
          </div>
          {product.description && <div className="desc">{product.description}</div>}
          <div className="row" style={{ marginTop: 20 }}>
            <Share url={`/@${shop.handle}/${product.slug}`} title={product.title} className="btn sm" />
            <span className="spacer" />
            <Report productId={product.id} />
          </div>
        </div></div>
      </div>
      {more.length > 0 && (
        <div className="wrap section">
          <div className="section-head"><h2 className="h2">Más de {shop.name}</h2><Link href={`/@${shop.handle}`}>Ver tienda →</Link></div>
          <ProductGrid products={more} showShop={false} />
        </div>
      )}
    </div>
  )
}
