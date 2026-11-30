'use client'
import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { usePathname, useRouter } from 'next/navigation'
import { call } from '@/lib/client'
import { supabase } from '@/lib/supabase'
import type { Me } from '@/lib/types'

type Ctx = { me: Me; refresh: () => Promise<void>; setMe: (m: Me) => void }
const PanelCtx = createContext<Ctx | null>(null)

export function usePanel(): Ctx {
  const ctx = useContext(PanelCtx)
  if (!ctx) throw new Error('usePanel outside the panel')
  return ctx
}

export function PanelProvider({ children, fallback }: { children: React.ReactNode; fallback: (me: Me, setMe: (m: Me) => void) => React.ReactNode }) {
  const router = useRouter()
  const path = usePathname()
  const [me, setMe] = useState<Me | null>(null)
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    setMe(await call<Me>('/me'))
  }, [])

  useEffect(() => {
    supabase().auth.getSession().then(async ({ data }) => {
      if (!data.session || data.session.user.is_anonymous) {
        router.replace(`/entrar?siguiente=${encodeURIComponent(path)}`)
        return
      }
      try { await refresh() } catch (e) { setError(e instanceof Error ? e.message : 'No pudimos cargar tu tienda.') }
    })
  }, [router, path, refresh])

  if (error) return <div className="center-page"><p className="error">{error}</p></div>
  if (!me) return <div className="center-page"><p className="muted pulse">Cargando tu tienda…</p></div>
  if (!me.shop) return <>{fallback(me, setMe)}</>
  return <PanelCtx.Provider value={{ me, refresh, setMe }}>{children}</PanelCtx.Provider>
}

/** PUTs a file to a signed Storage URL, reporting progress (fetch can't report upload progress). */
export function putFile(url: string, file: File, onProgress: (p: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('PUT', url)
    xhr.setRequestHeader('Content-Type', file.type || 'application/octet-stream')
    xhr.upload.onprogress = e => e.lengthComputable && onProgress(e.loaded / e.total)
    xhr.onload = () => (xhr.status < 300 ? resolve() : reject(new Error(`La subida falló (${xhr.status})`)))
    xhr.onerror = () => reject(new Error('Se cortó la conexión al subir.'))
    xhr.send(file)
  })
}

export const STATUS: Record<string, [string, string]> = {
  uploading: ['Subiendo', 'busy'], processing: ['Leyendo tu archivo…', 'busy'], draft: ['Listo para publicar', 'accent'],
  published: ['Publicado', 'ok'], held: ['En revisión', 'danger'], removed: ['Retirado', ''],
}
