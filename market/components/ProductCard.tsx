import Link from 'next/link'
import { money, RESOURCE_LABEL } from '@/lib/format'
import type { Product } from '@/lib/types'

export function ProductCard({ product, showShop = true, priority = false }: { product: Product; showShop?: boolean; priority?: boolean }) {
  const href = `/@${product.shop?.handle}/${product.slug}`
  return (
    <Link href={href} className="pcard">
      <div className="cover">
        {product.cover_url
          ? <img src={product.cover_url} alt="" loading={priority ? 'eager' : 'lazy'} decoding="async" />
          : null}
        <span className="badge">{product.format}{product.page_count ? ` · ${product.page_count} págs` : ''}</span>
      </div>
      <p className="t">{product.title}</p>
      {showShop && product.shop
        ? <p className="by" style={{ margin: 0 }}>{product.shop.name}</p>
        : <p className="by" style={{ margin: 0 }}>{RESOURCE_LABEL[product.resource_type] ?? 'Material'}</p>}
      <p className={`price${product.price_cents === 0 ? ' free' : ''}`} style={{ margin: 0 }}>{money(product.price_cents, product.currency)}</p>
    </Link>
  )
}

export function ProductGrid({ products, showShop = true, empty }: { products: Product[]; showShop?: boolean; empty?: React.ReactNode }) {
  if (!products.length) return <div className="empty">{empty ?? 'Aún no hay material aquí.'}</div>
  return (
    <div className="grid">
      {products.map((p, i) => <ProductCard key={p.id} product={p} showShop={showShop} priority={i < 4} />)}
    </div>
  )
}
