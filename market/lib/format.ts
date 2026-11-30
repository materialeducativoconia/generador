import type { Currency } from './types'

const LOCALE: Record<Currency, string> = { mxn: 'es-MX', eur: 'es-ES', usd: 'en-US' }

export function money(cents: number, currency: Currency, { free = true } = {}): string {
  if (cents === 0 && free) return 'Gratis'
  const whole = cents % 100 === 0
  const text = new Intl.NumberFormat(LOCALE[currency], {
    style: 'currency', currency: currency.toUpperCase(),
    minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: 2,
  }).format(cents / 100)
  return currency === 'mxn' ? `${text} MXN` : text
}

export const RESOURCE_LABEL: Record<string, string> = {
  worksheet: 'Fichas de trabajo', presentation: 'Presentación', planning: 'Planeación', game: 'Juego',
  reading: 'Lecturas', assessment: 'Evaluación', flashcards: 'Tarjetas', coloring: 'Para colorear',
  bundle: 'Paquete', other: 'Material',
}

export const COUNTRIES: Record<string, string> = {
  MX: 'México', ES: 'España', AR: 'Argentina', CO: 'Colombia', CL: 'Chile', PE: 'Perú', EC: 'Ecuador',
  GT: 'Guatemala', CR: 'Costa Rica', UY: 'Uruguay', DO: 'República Dominicana', US: 'Estados Unidos',
}

export const FLAG: Record<string, string> = {
  MX: '🇲🇽', ES: '🇪🇸', AR: '🇦🇷', CO: '🇨🇴', CL: '🇨🇱', PE: '🇵🇪', EC: '🇪🇨', GT: '🇬🇹', CR: '🇨🇷', UY: '🇺🇾',
  DO: '🇩🇴', US: '🇺🇸',
}

export const SUBJECTS = ['Lectoescritura', 'Matemáticas', 'Ciencias', 'Español', 'Inglés', 'Historia', 'Geografía',
  'Formación cívica', 'Arte', 'Educación física', 'Socioemocional', 'Planeación', 'Educación especial']

export const GRADES = ['Preescolar', '1.º primaria', '2.º primaria', '3.º primaria', '4.º primaria', '5.º primaria',
  '6.º primaria', 'Secundaria', 'Bachillerato']

export function bytes(n: number): string {
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

/** In-app browsers (Instagram, TikTok, Facebook) where Google refuses to sign in. */
export function inAppBrowser(ua: string): boolean {
  return /Instagram|FBAN|FBAV|FB_IAB|TikTok|musical_ly|Bytedance|Line\/|Snapchat/i.test(ua)
}
