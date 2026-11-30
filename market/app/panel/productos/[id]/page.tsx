'use client'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { use, useEffect, useMemo, useState } from 'react'
import { Gallery } from '@/components/Gallery'
import { STATUS, usePanel } from '@/components/panel'
import { Share } from '@/components/Share'
import { call } from '@/lib/client'
import { GRADES, money, RESOURCE_LABEL, SUBJECTS } from '@/lib/format'
import type { Currency, MyProduct } from '@/lib/types'

const FEE: Record<Currency, [number, number]> = { mxn: [0.036 * 1.16, 348], eur: [0.015, 25], usd: [0.029, 30] }
const MIN: Record<Currency, number> = { mxn: 1000, eur: 50, usd: 50 }

export default function EditProduct({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params)
  const { me } = usePanel()
  const router = useRouter()
  const [p, setP] = useState<MyProduct | null>(null)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [grades, setGrades] = useState<string[]>([])
  const [subjects, setSubjects] = useState<string[]>([])
  const [rtype, setRtype] = useState('worksheet')
  const [price, setPrice] = useState(0)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  function fill(x: MyProduct) {
    setP(x); setTitle(x.title); setDescription(x.description ?? ''); setGrades(x.grades); setSubjects(x.subjects)
    setRtype(x.resource_type); setPrice(x.price_cents)
  }
  useEffect(() => { call<{ product: MyProduct }>(`/me/products/${id}`).then(r => fill(r.product)).catch(e => setError(e.message)) }, [id])
  useEffect(() => {
    if (p?.status !== 'processing') return
    const t = setInterval(() => call<{ product: MyProduct }>(`/me/products/${id}`).then(r => { if (r.product.status !== 'processing') fill(r.product) }), 2500)
    return () => clearInterval(t)
  }, [p?.status, id])

  const currency = (p?.currency ?? me.shop!.currency) as Currency
  const share = useMemo(() => {
    const stripe = price ? Math.round(price * FEE[currency][0] + FEE[currency][1]) : 0
    const ours = Math.round(price * 0.12)
    return { stripe, ours, you: Math.max(0, price - ours - stripe) }
  }, [price, currency])

  async function save(): Promise<MyProduct | null> {
    setError('')
    if (price !== 0 && price < MIN[currency]) { setError(`El precio mínimo es ${money(MIN[currency], currency)} (o gratis).`); return null }
    const r = await call<{ product: MyProduct }>(`/me/products/${id}`, { method: 'PATCH', body: { title, description, grades, subjects, resource_type: rtype, price_cents: price } })
    fill(r.product)
    return r.product
  }

  async function act(kind: 'save' | 'publish' | 'unpublish' | 'delete') {
    setBusy(kind); setNotice('')
    try {
      if (kind === 'delete') {
        if (!confirm('¿Borrar este material? Si ya se vendió, quien lo compró lo sigue teniendo.')) return
        await call(`/me/products/${id}`, { method: 'DELETE' }); router.push('/panel'); return
      }
      const saved = await save()
      if (!saved) return
      if (kind === 'publish') {
        const r = await call<{ product: MyProduct; held: boolean }>(`/me/products/${id}/publish`, { method: 'POST' })
        fill(r.product)
        setNotice(r.held ? 'held' : 'published')
      } else if (kind === 'unpublish') {
        fill((await call<{ product: MyProduct }>(`/me/products/${id}/unpublish`, { method: 'POST' })).product)
      } else setNotice('saved')
    } catch (e) { setError(e instanceof Error ? e.message : 'Algo salió mal.') } finally { setBusy('') }
  }

  if (error && !p) return <p className="error">{error}</p>
  if (!p) return <p className="muted pulse">Cargando…</p>
  if (p.status === 'processing' || p.status === 'uploading') return (
    <div className="card" style={{ textAlign: 'center', padding: 40 }}>
      <p className="eyebrow pulse">Leyendo tu archivo</p>
      <h1 className="h3" style={{ fontSize: 20 }}>{p.file_name}</h1>
      <p className="muted">Estamos armando la portada, las páginas de muestra y la ficha. Tarda menos de un minuto.</p>
    </div>
  )
  const [label, tone] = STATUS[p.status]
  const images = [p.cover_url, ...(p.previews ?? [])].filter(Boolean) as string[]
  const toggle = (set: React.Dispatch<React.SetStateAction<string[]>>, v: string, max: number) => set(xs => xs.includes(v) ? xs.filter(x => x !== v) : xs.length < max ? [...xs, v] : xs)
  const presets = me.shop!.price_presets

  return (
    <div>
      <div className="row" style={{ marginBottom: 18 }}>
        <Link href="/panel" className="btn ghost sm">← Mi material</Link>
        <span className="spacer" />
        <span className={`tag ${tone}`}>{label}</span>
      </div>
      {notice === 'published' && (
        <div className="notice ok" style={{ marginBottom: 18 }}>
          <b>¡Publicado!</b> Ya está en tu tienda y en el buscador de Market.
          <div className="row" style={{ marginTop: 10 }}>
            <Share url={p.url} title={p.title} label="Compartir enlace" className="btn sm" />
            <Link href={p.url} className="btn sm">Ver cómo se ve</Link>
          </div>
        </div>
      )}
      {(notice === 'held' || p.status === 'held') && (
        <div className="notice danger" style={{ marginBottom: 18 }}>
          <b>Lo revisa una persona antes de publicarlo</b> (normalmente en menos de 24 h). Encontramos:
          <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>{(p.review?.reasons ?? []).map(r => <li key={r}>{r}</li>)}</ul>
          Si el material es tuyo, no tienes que hacer nada: te avisamos al aprobarlo.
        </div>
      )}
      {notice === 'saved' && <div className="notice ok" style={{ marginBottom: 18 }}>✓ Cambios guardados</div>}

      <div className="editor">
        <div><Gallery images={images} title={p.title} /><p className="small muted" style={{ marginTop: 8 }}>La portada y las muestras salen de tu archivo. Las muestras llevan «MUESTRA» encima.</p></div>
        <div className="stack" style={{ gap: 18 }}>
          <label className="field"><span>Título</span><input className="input" value={title} onChange={e => setTitle(e.target.value)} maxLength={120} /></label>
          <div className="field"><span>Precio</span>
            <div className="prices">
              <button type="button" className={price === 0 ? 'on' : ''} onClick={() => setPrice(0)}>Gratis</button>
              {presets.map(c => <button type="button" key={c} className={price === c ? 'on' : ''} onClick={() => setPrice(c)}>{money(c, currency).replace(' MXN', '')}</button>)}
            </div>
            <div className="prefix" style={{ marginTop: 8, maxWidth: 220 }}>
              <span>Otro: {currency === 'eur' ? '€' : '$'}</span>
              <input className="input" type="number" min={0} step="1" inputMode="decimal" value={price / 100 || ''} placeholder="0" onChange={e => setPrice(Math.round(Number(e.target.value) * 100))} />
            </div>
            {p.suggested_price_cents && p.suggested_price_cents !== price ? <small>Sugerido para un material así: <button type="button" className="btn ghost sm" style={{ padding: '0 6px', minHeight: 0, textDecoration: 'underline' }} onClick={() => setPrice(p.suggested_price_cents!)}>{money(p.suggested_price_cents, currency)}</button></small> : null}
            {price > 0 && (
              <div className="card" style={{ marginTop: 10, padding: 14 }}>
                <div className="split"><span>Precio</span><span>{money(price, currency)}</span></div>
                <div className="split"><span>Jelyx Market (12%)</span><span>− {money(share.ours, currency, { free: false })}</span></div>
                <div className="split"><span>Stripe (aprox.)</span><span>− {money(share.stripe, currency, { free: false })}</span></div>
                <div className="split total"><span>Te quedan por venta</span><span>≈ {money(share.you, currency, { free: false })}</span></div>
              </div>
            )}
          </div>
          <div className="field"><span>Grado</span><div className="chips">{GRADES.map(g => <button type="button" key={g} className={`chip${grades.includes(g) ? ' on' : ''}`} onClick={() => toggle(setGrades, g, 8)}>{g}</button>)}{grades.filter(g => !GRADES.includes(g)).map(g => <button type="button" key={g} className="chip on" onClick={() => toggle(setGrades, g, 8)}>{g}</button>)}</div></div>
          <div className="field"><span>Materia</span><div className="chips">{SUBJECTS.map(s => <button type="button" key={s} className={`chip${subjects.includes(s) ? ' on' : ''}`} onClick={() => toggle(setSubjects, s, 5)}>{s}</button>)}{subjects.filter(s => !SUBJECTS.includes(s)).map(s => <button type="button" key={s} className="chip on" onClick={() => toggle(setSubjects, s, 5)}>{s}</button>)}</div></div>
          <label className="field"><span>Tipo</span>
            <select className="input" value={rtype} onChange={e => setRtype(e.target.value)}>{Object.entries(RESOURCE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          </label>
          <label className="field"><span>Descripción</span><textarea className="input" style={{ minHeight: 180 }} value={description} onChange={e => setDescription(e.target.value)} maxLength={4000} /><small>La escribimos a partir de tu archivo. Cámbiala con tus palabras si quieres.</small></label>
          {error && <p className="error">{error}</p>}
          <div className="row">
            {p.status === 'published'
              ? <><button className="btn primary big" onClick={() => act('save')} disabled={!!busy}>{busy === 'save' ? 'Guardando…' : 'Guardar cambios'}</button><button className="btn" onClick={() => act('unpublish')} disabled={!!busy}>Despublicar</button></>
              : <><button className="btn primary big" onClick={() => act('publish')} disabled={!!busy || p.status === 'held'}>{busy === 'publish' ? 'Publicando…' : 'Publicar'}</button><button className="btn" onClick={() => act('save')} disabled={!!busy}>Guardar borrador</button></>}
            <span className="spacer" />
            <button className="btn ghost danger sm" onClick={() => act('delete')} disabled={!!busy}>Borrar</button>
          </div>
        </div>
      </div>
    </div>
  )
}
