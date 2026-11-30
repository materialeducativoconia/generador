'use client'
import Link from 'next/link'
import { use, useEffect, useState } from 'react'
import { call } from '@/lib/client'
import type { Product } from '@/lib/types'

type Info = { product: Product; email: string; bought_at: string }

export default function DownloadPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = use(params)
  const [info, setInfo] = useState<Info | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [fresh, setFresh] = useState(false)

  useEffect(() => {
    setFresh(new URLSearchParams(location.search).has('nuevo'))
    call<Info>(`/downloads/${encodeURIComponent(token)}`, { auth: false }).then(setInfo).catch(e => setError(e.message))
  }, [token])

  async function download() {
    setBusy(true)
    try {
      const { url } = await call<{ url: string }>(`/downloads/${encodeURIComponent(token)}/file`, { method: 'POST', auth: false })
      location.href = url
    } catch (e) { setError(e instanceof Error ? e.message : 'No se pudo descargar.') } finally { setTimeout(() => setBusy(false), 1500) }
  }

  if (error) return (
    <div className="center-page"><div className="card lift auth-card" style={{ textAlign: 'center' }}>
      <h1 className="h2">Enlace no válido</h1><p className="muted">{error}</p>
      <Link className="btn primary block" href="/descargas">Recuperar mis descargas</Link>
    </div></div>
  )
  if (!info) return <div className="center-page"><p className="muted pulse">Cargando…</p></div>
  const p = info.product
  return (
    <div className="center-page">
      <div className="card lift auth-card">
        {fresh && <div className="notice ok" style={{ marginBottom: 18, fontWeight: 600 }}>✓ ¡Listo! Ya es tuyo</div>}
        <div className="row" style={{ alignItems: 'flex-start', flexWrap: 'nowrap', gap: 14 }}>
          {p.cover_url && <img src={p.cover_url} alt="" style={{ width: 84, borderRadius: 10, border: '1px solid var(--border)' }} />}
          <div>
            <h1 className="h3" style={{ fontSize: 18 }}>{p.title}</h1>
            <p className="muted small" style={{ margin: '4px 0 0' }}>de {p.shop?.name} · {p.format}{p.page_count ? ` · ${p.page_count} págs` : ''}</p>
          </div>
        </div>
        <button className="btn primary big block" style={{ marginTop: 20 }} onClick={download} disabled={busy}>{busy ? 'Descargando…' : '⬇ Descargar'}</button>
        <p className="small muted" style={{ marginTop: 14 }}>También te lo enviamos a <b>{info.email}</b>. Este enlace sirve siempre: guárdalo.</p>
        {p.shop && <Link href={`/@${p.shop.handle}`} className="btn block" style={{ marginTop: 8 }}>Ver más de {p.shop.name}</Link>}
      </div>
    </div>
  )
}
