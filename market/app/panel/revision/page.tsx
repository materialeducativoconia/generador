'use client'
import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'
import { usePanel } from '@/components/panel'
import { call } from '@/lib/client'
import { money } from '@/lib/format'
import type { Product } from '@/lib/types'

type Held = Product & { status: string; review: { reasons: string[] } | null; reports: { reason: string; details: string }[] }

export default function Review() {
  const { me } = usePanel()
  const [items, setItems] = useState<Held[] | null>(null)
  const load = useCallback(() => call<{ products: Held[] }>('/admin/review').then(r => setItems(r.products)), [])
  useEffect(() => { if (me.profile.staff) load() }, [me.profile.staff, load])
  if (!me.profile.staff) return <p className="muted">Solo para el equipo.</p>
  async function decide(id: string, action: 'approve' | 'remove') {
    await call(`/admin/products/${id}`, { body: { action } })
    load()
  }
  return (
    <div>
      <h1 className="h2">Revisión</h1>
      <p className="muted">Lo que la revisión automática retuvo y lo que reportaron las compradoras.</p>
      {items === null ? <p className="muted pulse">Cargando…</p> : items.length === 0 ? <div className="empty">Nada pendiente 🎉</div> : (
        <div className="list" style={{ marginTop: 16 }}>
          {items.map(p => (
            <div key={p.id} className="item" style={{ alignItems: 'flex-start' }}>
              <div className="thumb">{p.cover_url && <img src={p.cover_url} alt="" />}</div>
              <div className="body">
                <b>{p.title}</b>
                <span>@{p.shop?.handle} · {money(p.price_cents, p.currency)} · {p.status}</span>
                <ul className="small" style={{ margin: '6px 0', paddingLeft: 16 }}>
                  {(p.review?.reasons ?? []).map(r => <li key={r}>{r}</li>)}
                  {p.reports.map((r, i) => <li key={i}>Reporte: {r.reason}{r.details ? ` · ${r.details}` : ''}</li>)}
                </ul>
                <div className="row">
                  <Link className="btn sm" href={`/@${p.shop?.handle}/${p.slug}`} target="_blank">Ver</Link>
                  {p.previews?.[0] && <a className="btn sm" href={p.previews[0]} target="_blank" rel="noreferrer">Muestra</a>}
                  <button className="btn sm accent" onClick={() => decide(p.id, 'approve')}>Aprobar</button>
                  <button className="btn sm danger" onClick={() => decide(p.id, 'remove')}>Retirar</button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
