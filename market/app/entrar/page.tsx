'use client'
import { useRouter } from 'next/navigation'
import { useEffect, useState } from 'react'
import { inAppBrowser } from '@/lib/format'
import { supabase } from '@/lib/supabase'

const NEXT_KEY = 'market:next'

function nextPath(): string {
  const n = new URLSearchParams(location.search).get('siguiente') ?? '/panel'
  return n.startsWith('/') && !n.startsWith('//') ? n : '/panel'
}

export default function SignIn() {
  const router = useRouter()
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [inApp, setInApp] = useState(false)

  useEffect(() => {
    setInApp(inAppBrowser(navigator.userAgent))
    supabase().auth.getSession().then(({ data }) => { if (data.session && !data.session.user.is_anonymous) router.replace(nextPath()) })
  }, [router])

  function remember() { try { sessionStorage.setItem(NEXT_KEY, nextPath()) } catch { /* ignore */ } }

  async function google() {
    remember()
    setError('')
    const { error } = await supabase().auth.signInWithOAuth({ provider: 'google', options: { redirectTo: `${location.origin}/auth/callback` } })
    if (error) setError(error.message)
  }

  async function magic(e: React.FormEvent) {
    e.preventDefault()
    remember(); setBusy(true); setError('')
    const { error } = await supabase().auth.signInWithOtp({ email: email.trim(), options: { emailRedirectTo: `${location.origin}/auth/callback`, shouldCreateUser: true } })
    setBusy(false)
    if (error) setError('No pudimos enviar el correo. Revisa la dirección e intenta de nuevo.')
    else setSent(true)
  }

  return (
    <div className="center-page">
      <div className="card lift auth-card">
        <p className="eyebrow">Mi tienda</p>
        <h1 className="h2">Entra para abrir o administrar tu tienda</h1>
        <p className="muted">Es la misma cuenta de Jelyx Docs, si ya tienes una.</p>
        {inApp && <p className="notice busy">Estás dentro de Instagram o TikTok, donde Google no deja entrar. Usa tu correo, o abre esta página en Safari o Chrome (menú ⋯ → «Abrir en el navegador»).</p>}
        {!inApp && (
          <button className="btn big block google" onClick={google} style={{ marginTop: 16 }}>
            <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true"><path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z"/><path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z"/><path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z"/><path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z"/></svg>
            Continuar con Google
          </button>
        )}
        {!inApp && <div className="divider">o con tu correo</div>}
        {sent ? (
          <p className="notice ok" style={{ marginTop: 12 }}>Te enviamos un enlace a <b>{email}</b>. Ábrelo desde este mismo dispositivo para entrar.</p>
        ) : (
          <form onSubmit={magic} style={{ marginTop: inApp ? 16 : 0 }}>
            <input className="input" type="email" required autoComplete="email" placeholder="tucorreo@gmail.com" value={email} onChange={e => setEmail(e.target.value)} />
            <button className="btn primary big block" style={{ marginTop: 10 }} disabled={busy}>{busy ? 'Enviando…' : 'Enviarme un enlace para entrar'}</button>
          </form>
        )}
        {error && <p className="error">{error}</p>}
      </div>
    </div>
  )
}
