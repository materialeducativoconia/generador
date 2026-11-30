'use client'
import { useEffect, useState } from 'react'
import { call } from '@/lib/client'
import { COUNTRIES, SUBJECTS } from '@/lib/format'
import type { Accent, Me } from '@/lib/types'
import { Avatar } from './Avatar'
import { putFile } from './panel'

const ACCENTS: Accent[] = ['violet', 'coral', 'mint', 'sky', 'sun', 'rose']

export function ShopForm({ me, onSaved, first = false }: { me: Me; onSaved: (m: Me) => void; first?: boolean }) {
  const shop = me.shop
  const [name, setName] = useState(shop?.name ?? me.profile.name ?? '')
  const [handle, setHandle] = useState(shop?.handle ?? me.suggested_handle ?? '')
  const [bio, setBio] = useState(shop?.bio ?? '')
  const [country, setCountry] = useState(shop?.country ?? guessCountry())
  const [subjects, setSubjects] = useState<string[]>(shop?.subjects ?? [])
  const [accent, setAccent] = useState<Accent>(shop?.accent ?? 'violet')
  const [links, setLinks] = useState<Record<string, string>>(shop?.links ?? {})
  const [avatar, setAvatar] = useState<{ key: string; url: string } | null>(null)
  const [free, setFree] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    const h = handle.toLowerCase()
    if (h.length < 3) { setFree(null); return }
    const id = setTimeout(() => call<{ available: boolean }>(`/handles/${encodeURIComponent(h)}`).then(r => setFree(r.available)).catch(() => setFree(null)), 350)
    return () => clearTimeout(id)
  }, [handle])

  async function pickAvatar(file: File | undefined) {
    if (!file) return
    const r = await call<{ key: string; upload_url: string; public_url: string }>('/me/avatar', { body: { content_type: file.type, size: file.size } })
    await putFile(r.upload_url, file, () => {})
    setAvatar({ key: r.key, url: URL.createObjectURL(file) })
  }

  async function save(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true); setError(''); setSaved(false)
    try {
      const m = await call<Me>('/me/shop', { method: 'PUT', body: { name, handle: handle.toLowerCase(), bio, country, subjects, accent, links, avatar_key: avatar?.key ?? null } })
      onSaved(m); setSaved(true)
    } catch (err) { setError(err instanceof Error ? err.message : 'No se pudo guardar.') } finally { setBusy(false) }
  }

  const toggle = (s: string) => setSubjects(v => v.includes(s) ? v.filter(x => x !== s) : v.length < 6 ? [...v, s] : v)

  return (
    <form onSubmit={save} className="stack" style={{ maxWidth: 620 }}>
      <div className="row" style={{ gap: 16 }} data-accent={accent}>
        <Avatar name={name || 'J'} url={avatar?.url ?? shop?.avatar_url ?? me.profile.avatar_url} />
        <label className="btn sm" style={{ cursor: 'pointer' }}>
          Cambiar foto
          <input type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={e => pickAvatar(e.target.files?.[0])} />
        </label>
      </div>
      <label className="field"><span>Nombre de tu tienda</span>
        <input className="input" value={name} onChange={e => setName(e.target.value)} required minLength={2} maxLength={60} placeholder="Maestra Ana · Primaria" />
      </label>
      <label className="field"><span>Tu enlace</span>
        <div className="prefix"><span>market.jelyx.app/@</span>
          <input className="input" value={handle} onChange={e => setHandle(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ''))} required minLength={3} maxLength={30} />
        </div>
        <small>{free === false ? <span className="error">Ese enlace ya está ocupado. Prueba otro.</span> : free ? '✓ Disponible. Es el que pondrás en tu bio de Instagram y TikTok.' : 'Letras minúsculas, números y guiones.'}</small>
      </label>
      <label className="field"><span>Una frase sobre ti</span>
        <textarea className="input" style={{ minHeight: 80 }} value={bio} onChange={e => setBio(e.target.value)} maxLength={280} placeholder="Material de lectoescritura para 1.º y 2.º de primaria. 12 años en el aula." />
      </label>
      <label className="field"><span>País</span>
        <select className="input" value={country} onChange={e => setCountry(e.target.value)}>
          {Object.entries(COUNTRIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <small>Vendes en {country === 'MX' ? 'pesos mexicanos' : country === 'ES' ? 'euros' : 'dólares'}.</small>
      </label>
      <div className="field"><span>Materias (hasta 6)</span>
        <div className="chips">{SUBJECTS.map(s => <button type="button" key={s} className={`chip${subjects.includes(s) ? ' on' : ''}`} onClick={() => toggle(s)}>{s}</button>)}</div>
      </div>
      <div className="field"><span>Color de tu tienda</span>
        <div className="accents">{ACCENTS.map(a => <button type="button" key={a} data-accent={a} className={a === accent ? 'on' : ''} onClick={() => setAccent(a)} aria-label={a} />)}</div>
      </div>
      {!first && (
        <div className="field"><span>Tus redes (opcional)</span>
          <div className="stack">
            {['instagram', 'tiktok', 'facebook'].map(k => (
              <div className="prefix" key={k}><span style={{ textTransform: 'capitalize', minWidth: 90 }}>{k}</span>
                <input className="input" placeholder="@usuario" value={links[k] ?? ''} onChange={e => setLinks(l => ({ ...l, [k]: e.target.value }))} />
              </div>
            ))}
          </div>
        </div>
      )}
      {error && <p className="error">{error}</p>}
      <button className="btn primary big" disabled={busy || free === false}>{busy ? 'Guardando…' : first ? 'Abrir mi tienda' : saved ? '✓ Guardado' : 'Guardar cambios'}</button>
    </form>
  )
}

function guessCountry(): string {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
    if (tz.startsWith('Europe/Madrid') || tz.startsWith('Atlantic/Canary')) return 'ES'
    if (tz.startsWith('America/Bogota')) return 'CO'
    if (tz.startsWith('America/Argentina')) return 'AR'
    if (tz.startsWith('America/Santiago')) return 'CL'
    if (tz.startsWith('America/Lima')) return 'PE'
  } catch { /* ignore */ }
  return 'MX'
}
