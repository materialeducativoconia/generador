'use client'
import { supabase } from './supabase'

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message) }
}

/** Browser calls to the Market API (through the /api rewrite), with the teacher's token when she is signed in. */
export async function call<T>(path: string, init: { method?: string; body?: unknown; auth?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (init.body !== undefined) headers['Content-Type'] = 'application/json'
  if (init.auth !== false) {
    const { data } = await supabase().auth.getSession()
    if (data.session) headers.Authorization = `Bearer ${data.session.access_token}`
  }
  const res = await fetch(`/api/market${path}`, {
    method: init.method ?? (init.body !== undefined ? 'POST' : 'GET'), headers,
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
  })
  const json = await res.json().catch(() => ({}))
  if (!res.ok) {
    const err = json?.error ?? {}
    throw new ApiError(res.status, err.code ?? 'error', err.message ?? 'Algo salió mal. Intenta de nuevo.')
  }
  return json as T
}
