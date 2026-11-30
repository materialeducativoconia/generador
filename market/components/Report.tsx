'use client'
import { useState } from 'react'
import { call } from '@/lib/client'

const REASONS = [
  ['copyright', 'Es mío y lo publicó otra persona'],
  ['copied', 'Parece copiado de otra tienda o editorial'],
  ['inappropriate', 'Contenido inapropiado'],
  ['broken', 'El archivo no abre o no es lo que dice'],
  ['other', 'Otro motivo'],
] as const

export function Report({ productId }: { productId: string }) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState<string>('copied')
  const [details, setDetails] = useState('')
  const [email, setEmail] = useState('')
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)

  async function send(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    try {
      await call('/reports', { body: { product_id: productId, reason, details, email: email || null }, auth: false })
      setDone(true)
    } finally { setBusy(false) }
  }

  return (
    <>
      <button type="button" className="btn ghost sm" onClick={() => setOpen(true)} style={{ color: 'var(--muted)' }}>Reportar</button>
      {open && (
        <div className="overlay" onClick={() => setOpen(false)}>
          <form className="sheet" onClick={e => e.stopPropagation()} onSubmit={send}>
            {done ? (
              <>
                <h2 className="h3" style={{ fontSize: 20 }}>Gracias por avisarnos</h2>
                <p className="muted">Lo revisa una persona del equipo. Si es un reclamo de derechos de autor, el material se retira mientras lo revisamos.</p>
                <button type="button" className="btn primary block" onClick={() => setOpen(false)}>Cerrar</button>
              </>
            ) : (
              <>
                <h2 className="h3" style={{ fontSize: 20 }}>Reportar este material</h2>
                <div className="stack" style={{ marginTop: 14 }}>
                  {REASONS.map(([k, v]) => (
                    <label key={k} className="row" style={{ gap: 10, cursor: 'pointer' }}>
                      <input type="radio" name="reason" checked={reason === k} onChange={() => setReason(k)} /> {v}
                    </label>
                  ))}
                  <textarea className="input" placeholder="Cuéntanos más (opcional)" value={details} onChange={e => setDetails(e.target.value)} maxLength={2000} />
                  <input className="input" type="email" placeholder="Tu correo, por si necesitamos preguntarte (opcional)" value={email} onChange={e => setEmail(e.target.value)} />
                </div>
                <button className="btn primary block" style={{ marginTop: 16 }} disabled={busy}>Enviar reporte</button>
              </>
            )}
          </form>
        </div>
      )}
    </>
  )
}
