'use client'
import Link from 'next/link'
import { useEffect, useRef, useState } from 'react'
import { putFile, STATUS } from '@/components/panel'
import { call } from '@/lib/client'
import { bytes, money } from '@/lib/format'
import type { MyProduct } from '@/lib/types'

type Row = { id?: string; file: File; progress: number; error?: string; product?: MyProduct }
const ACCEPT = '.pdf,.pptx,.docx,.zip,application/pdf'

export default function Upload() {
  const [rows, setRows] = useState<Row[]>([])
  const [over, setOver] = useState(false)
  const [welcome, setWelcome] = useState(false)
  const [error, setError] = useState('')
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => { setWelcome(new URLSearchParams(location.search).has('bienvenida')) }, [])

  // While any file is still being read, refresh what the server knows about them.
  const pending = rows.some(r => r.id && (!r.product || r.product.status === 'processing' || r.product.status === 'uploading'))
  useEffect(() => {
    if (!pending) return
    const id = setInterval(async () => {
      const { products } = await call<{ products: MyProduct[] }>('/me/products')
      const byId = new Map(products.map(p => [p.id, p]))
      setRows(rs => rs.map(r => (r.id && byId.has(r.id) && r.progress >= 1 ? { ...r, product: byId.get(r.id) } : r)))
    }, 2500)
    return () => clearInterval(id)
  }, [pending])

  async function add(list: FileList | File[]) {
    const files = Array.from(list).slice(0, 30)
    if (!files.length) return
    setError('')
    const start = rows.length
    setRows(rs => [...rs, ...files.map(file => ({ file, progress: 0 }))])
    let uploads: { product_id: string; upload_url: string }[]
    try {
      uploads = (await call<{ uploads: { product_id: string; upload_url: string }[] }>('/me/uploads', {
        body: { files: files.map(f => ({ name: f.name, size: f.size, type: f.type || 'application/octet-stream' })) },
      })).uploads
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No pudimos empezar la subida.')
      setRows(rs => rs.slice(0, start))
      return
    }
    await Promise.all(files.map(async (file, i) => {
      const n = start + i
      const u = uploads[i]
      setRows(rs => rs.map((r, k) => (k === n ? { ...r, id: u.product_id } : r)))
      try {
        await putFile(u.upload_url, file, p => setRows(rs => rs.map((r, k) => (k === n ? { ...r, progress: Math.min(0.99, p) } : r))))
        await call(`/me/products/${u.product_id}/uploaded`, { method: 'POST' })
        setRows(rs => rs.map((r, k) => (k === n ? { ...r, progress: 1 } : r)))
      } catch (e) {
        setRows(rs => rs.map((r, k) => (k === n ? { ...r, error: e instanceof Error ? e.message : 'Falló la subida' } : r)))
      }
    }))
  }

  const ready = rows.filter(r => r.product?.status === 'draft')

  async function publishReady() {
    for (const r of ready) {
      const res = await call<{ product: MyProduct }>(`/me/products/${r.id}/publish`, { method: 'POST' }).catch(() => null)
      if (res) setRows(rs => rs.map(x => (x.id === r.id ? { ...x, product: res.product } : x)))
    }
  }

  return (
    <div>
      {welcome && <div className="notice ok" style={{ marginBottom: 18 }}><b>¡Tu tienda está abierta!</b> Ahora sube tu material: arrastra varios archivos a la vez si quieres.</div>}
      <h1 className="h2">Subir material</h1>
      <p className="muted" style={{ margin: '6px 0 20px' }}>Leemos cada archivo y llenamos el título, la descripción, el grado, la materia y un precio sugerido. Tú solo revisas.</p>
      <div className={`drop${over ? ' over' : ''}`} role="button" tabIndex={0}
        onClick={() => input.current?.click()} onKeyDown={e => (e.key === 'Enter' || e.key === ' ') && input.current?.click()}
        onDragOver={e => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
        onDrop={e => { e.preventDefault(); setOver(false); add(e.dataTransfer.files) }}>
        <b>Suelta aquí tus archivos</b>
        <span className="muted">o toca para elegirlos · PDF, PowerPoint, Word o ZIP · hasta 200 MB</span>
        <input ref={input} type="file" multiple accept={ACCEPT} hidden onChange={e => { if (e.target.files) add(e.target.files); e.target.value = '' }} />
      </div>
      {error && <p className="error">{error}</p>}

      {rows.length > 0 && (
        <>
          <div className="row" style={{ margin: '28px 0 12px' }}>
            <h2 className="h3">Tus archivos</h2><span className="spacer" />
            {ready.length > 0 && <button className="btn accent sm" onClick={publishReady}>Publicar {ready.length === 1 ? 'el listo' : `los ${ready.length} listos`}</button>}
          </div>
          <div className="list">
            {rows.map((r, i) => {
              const p = r.product
              const [label, tone] = r.error ? ['Error', 'danger'] : p ? STATUS[p.status] : r.progress >= 1 ? STATUS.processing : ['Subiendo', 'busy']
              const body = (
                <>
                  <div className="thumb">{p?.cover_url ? <img src={p.cover_url} alt="" /> : 'PDF'}</div>
                  <div className="body">
                    <b>{p?.title || r.file.name}</b>
                    {r.error ? <span className="error" style={{ margin: 0 }}>{r.error}</span>
                      : p && p.status !== 'processing' ? <span>{money(p.price_cents, p.currency)} · {p.grades.concat(p.subjects).slice(0, 3).join(' · ') || 'Revisa los datos'}</span>
                      : <span>{bytes(r.file.size)}</span>}
                    {r.progress < 1 && !r.error && <div className="bar"><i style={{ width: `${Math.round(r.progress * 100)}%` }} /></div>}
                  </div>
                  <span className={`tag ${tone}${label === STATUS.processing[0] ? ' pulse' : ''}`}>{label}</span>
                </>
              )
              return p && p.status !== 'processing' ? <Link key={i} href={`/panel/productos/${p.id}`} className="item">{body}</Link> : <div key={i} className="item">{body}</div>
            })}
          </div>
          <p className="small muted" style={{ marginTop: 12 }}>Toca cada uno para revisar la ficha, cambiar el precio o ver las muestras antes de publicar.</p>
        </>
      )}
    </div>
  )
}
