'use client'
import { useState } from 'react'

export function Gallery({ images, title }: { images: string[]; title: string }) {
  const [i, setI] = useState(0)
  if (!images.length) return <div className="gallery"><div className="main" /></div>
  return (
    <div className="gallery">
      <div className="main"><img src={images[i]} alt={i === 0 ? `Portada de ${title}` : `Página de muestra ${i}`} /></div>
      {images.length > 1 && (
        <div className="thumbs" role="tablist" aria-label="Páginas de muestra">
          {images.map((src, n) => (
            <button key={src} type="button" className={n === i ? 'on' : ''} onClick={() => setI(n)} aria-label={n === 0 ? 'Portada' : `Muestra ${n}`} aria-selected={n === i} role="tab">
              <img src={src} alt="" loading="lazy" />
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
