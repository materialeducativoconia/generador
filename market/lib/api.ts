/** Server-side reads of the public Market API. Pages are cached a minute: fast for links shared on social. */
const API_URL = process.env.API_URL ?? 'http://localhost:8000'
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL ?? 'https://market.jelyx.app').replace(/\/$/, '')

export class NotFound extends Error {}

export async function get<T>(path: string, revalidate = 60): Promise<T> {
  const res = await fetch(`${API_URL}/api/market${path}`, { next: { revalidate } })
  if (res.status === 404) throw new NotFound(path)
  if (!res.ok) throw new Error(`${path}: ${res.status}`)
  return res.json() as Promise<T>
}
