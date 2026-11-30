'use client'
import { useRouter } from 'next/navigation'
import { useEffect, useState } from 'react'
import { supabase } from '@/lib/supabase'

export default function Callback() {
  const router = useRouter()
  const [error, setError] = useState('')
  useEffect(() => {
    // supabase-js exchanges the ?code= by itself (PKCE); getSession waits for it.
    supabase().auth.getSession().then(({ data, error }) => {
      if (error || !data.session) { setError('No pudimos iniciar tu sesión. Intenta de nuevo.'); return }
      let next = '/panel'
      try { next = sessionStorage.getItem('market:next') ?? '/panel'; sessionStorage.removeItem('market:next') } catch { /* ignore */ }
      router.replace(next.startsWith('/') && !next.startsWith('//') ? next : '/panel')
    })
  }, [router])
  return <div className="center-page"><p className={error ? 'error' : 'muted pulse'}>{error || 'Entrando…'}</p></div>
}
