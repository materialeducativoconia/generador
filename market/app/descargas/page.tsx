'use client'
import { useState } from 'react'
import { call } from '@/lib/client'

export default function Downloads() {
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState(false)
  const [busy, setBusy] = useState(false)
  async function send(e: React.FormEvent) {
    e.preventDefault(); setBusy(true)
    try { await call('/downloads/resend', { body: { email }, auth: false }); setSent(true) } finally { setBusy(false) }
  }
  return (
    <div className="center-page">
      <form className="card lift auth-card" onSubmit={send}>
        <p className="eyebrow">Mis descargas</p>
        <h1 className="h2">Recupera lo que compraste</h1>
        {sent ? <p className="notice ok" style={{ marginTop: 16 }}>Si hay compras con <b>{email}</b>, te acabamos de enviar los enlaces. Revisa también la carpeta de spam o promociones.</p> : (
          <>
            <p className="muted">Escribe el correo con el que compraste y te enviamos de nuevo todos tus enlaces de descarga.</p>
            <input className="input" type="email" required autoComplete="email" placeholder="tucorreo@gmail.com" value={email} onChange={e => setEmail(e.target.value)} />
            <button className="btn primary big block" style={{ marginTop: 12 }} disabled={busy}>Enviarme mis descargas</button>
          </>
        )}
      </form>
    </div>
  )
}
