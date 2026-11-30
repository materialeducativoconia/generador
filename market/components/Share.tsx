'use client'
import { useState } from 'react'

/** The phone's own share sheet (WhatsApp, Instagram…) where there is one; otherwise copies the link. */
export function Share({ url, title, label = 'Compartir', className = 'btn' }: { url: string; title: string; label?: string; className?: string }) {
  const [copied, setCopied] = useState(false)
  async function share() {
    const full = url.startsWith('http') ? url : `${location.origin}${url}`
    if (navigator.share) {
      try { await navigator.share({ title, url: full }); return } catch { /* cancelled: fall back to copying */ }
    }
    await navigator.clipboard?.writeText(full)
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }
  return <button type="button" className={className} onClick={share}>{copied ? '✓ Enlace copiado' : label}</button>
}
