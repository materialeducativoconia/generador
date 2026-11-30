'use client'
import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'
import { Share } from '@/components/Share'
import { STATUS, usePanel } from '@/components/panel'
import { call } from '@/lib/client'
import { money } from '@/lib/format'
import type { MyProduct } from '@/lib/types'

export default function MyMaterial() {
  const { me } = usePanel()
  const shop = me.shop!
  const stats = me.stats!
  const [products, setProducts] = useState<MyProduct[] | null>(null)
  const load = useCallback(() => call<{ products: MyProduct[] }>('/me/products').then(r => setProducts(r.products)), [])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (!products?.some(p => p.status === 'processing' || p.status === 'uploading')) return
    const id = setInterval(load, 3000)
    return () => clearInterval(id)
  }, [products, load])

  const ready = products?.filter(p => p.status === 'draft') ?? []
  async function publishAll() {
    for (const p of ready) await call(`/me/products/${p.id}/publish`, { method: 'POST' }).catch(() => null)
    load()
  }

  return (
    <div className="stack" style={{ gap: 0 }}>
      <div className="row" style={{ marginBottom: 20 }}>
        <div>
          <h1 className="h2">Hola, {shop.name.split(' ')[0]} 👋</h1>
          <p className="muted small" style={{ margin: '4px 0 0' }}>Tu tienda: <Link href={`/@${shop.handle}`} style={{ textDecoration: 'underline' }}>market.jelyx.app/@{shop.handle}</Link></p>
        </div>
        <span className="spacer" />
        <Share url={`/@${shop.handle}`} title={shop.name} label="Compartir mi tienda" className="btn" />
        <Link href="/panel/subir" className="btn primary">+ Subir material</Link>
      </div>
      <div className="kpis">
        <div className="kpi"><small>Publicados</small><b>{stats.published}</b></div>
        <div className="kpi"><small>Ventas</small><b>{stats.sales}</b></div>
        <div className="kpi"><small>Descargas gratis</small><b>{stats.free_downloads}</b></div>
        <div className="kpi"><small>Ganado</small><b>{money(stats.earned_cents, shop.currency, { free: false })}</b></div>
      </div>
      {stats.owed_cents > 0 && !shop.payouts_enabled && (
        <div className="notice busy" style={{ marginTop: 16 }}>
          Tienes {money(stats.owed_cents, shop.currency, { free: false })} esperando. <Link href="/panel/cobros" style={{ fontWeight: 600, textDecoration: 'underline' }}>Activa tus cobros</Link> para recibirlos (5 minutos).
        </div>
      )}
      <div className="row" style={{ margin: '32px 0 12px' }}>
        <h2 className="h3">Mi material</h2>
        <span className="spacer" />
        {ready.length > 1 && <button className="btn sm accent" onClick={publishAll}>Publicar los {ready.length} listos</button>}
      </div>
      {products === null ? <p className="muted pulse">Cargando…</p> : products.length === 0 ? (
        <Link href="/panel/subir" className="drop" style={{ display: 'block' }}>
          <b>Sube tu primer material</b>
          <span className="muted">Arrastra tus PDFs: nosotros escribimos la ficha y armamos las muestras.</span>
        </Link>
      ) : (
        <div className="list">
          {products.map(p => {
            const [label, tone] = STATUS[p.status] ?? ['', '']
            return (
              <Link key={p.id} href={`/panel/productos/${p.id}`} className="item">
                <div className="thumb">{p.cover_url ? <img src={p.cover_url} alt="" /> : <span className="pulse">···</span>}</div>
                <div className="body">
                  <b>{p.title || p.file_name}</b>
                  <span>{money(p.price_cents, p.currency)}{p.sales_count ? ` · ${p.sales_count} ${p.sales_count === 1 ? 'venta' : 'ventas'}` : ''}</span>
                </div>
                <span className={`tag ${tone}${p.status === 'processing' ? ' pulse' : ''}`}>{label}</span>
              </Link>
            )
          })}
        </div>
      )}
    </div>
  )
}
