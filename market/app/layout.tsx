import type { Metadata, Viewport } from 'next'
import { Geist } from 'next/font/google'
import { Footer, Header } from '@/components/chrome'
import { SITE_URL } from '@/lib/api'
import './globals.css'

const geist = Geist({ subsets: ['latin'], variable: '--font-geist', display: 'swap' })

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: 'Jelyx Market: material educativo hecho por maestras', template: '%s · Jelyx Market' },
  description: 'Fichas, planeaciones, presentaciones y juegos hechos por maestras de Latinoamérica y España. Compra con tu correo y descarga al instante.',
  openGraph: { siteName: 'Jelyx Market', locale: 'es_MX', type: 'website' },
  twitter: { card: 'summary_large_image' },
  icons: { icon: '/favicon.svg' },
}

export const viewport: Viewport = { themeColor: '#ffffff', width: 'device-width', initialScale: 1 }

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es" className={geist.variable}>
      <body>
        <Header />
        <main>{children}</main>
        <Footer />
      </body>
    </html>
  )
}
