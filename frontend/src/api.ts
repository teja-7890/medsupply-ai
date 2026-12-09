import { useCallback, useEffect, useState } from 'react'
import type { Envelope, Meta } from './types'

const BASE: string = import.meta.env.VITE_API_URL ?? ''

export interface RequestOptions {
  method?: 'GET' | 'POST'
  body?: unknown
}

/** Fetch JSON from the API; throws an Error with the server's message on failure. */
export async function api<T = unknown>(path: string, options: RequestOptions = {}): Promise<T> {
  const res = await fetch(BASE + path, {
    method: options.method ?? 'GET',
    headers: { 'Content-Type': 'application/json' },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = (await res.json()) as { detail?: unknown }
      detail = typeof body.detail === 'string' ? body.detail : 'The request was not valid.'
    } catch {
      /* body was not JSON */
    }
    throw new Error(`${res.status}: ${detail}`)
  }
  return (await res.json()) as T
}

/** Add the user's facility context (if any) to an API path. */
export function withContext(path: string, facility: string): string {
  if (!facility) return path
  return `${path}${path.includes('?') ? '&' : '?'}facility=${encodeURIComponent(facility)}`
}

export interface ApiState<T> {
  loading: boolean
  error: string | null
  data: T | null
  meta: Meta | null
  reload: () => void
}

/**
 * Load an API path and expose loading / error / data state plus a reload function.
 * Changing `path` or `refreshKey` reloads; the previous data stays on screen while refreshing.
 */
export function useApi<T>(path: string, refreshKey = 0): ApiState<T> {
  const [state, setState] = useState<Omit<ApiState<T>, 'reload'>>({
    loading: true,
    error: null,
    data: null,
    meta: null,
  })
  const load = useCallback(() => {
    setState((previous) => ({ ...previous, loading: previous.data == null, error: null }))
    api<Envelope<T>>(path)
      .then((envelope) => {
        setState({ loading: false, error: null, data: envelope.data, meta: envelope })
      })
      .catch((error: unknown) => {
        setState({
          loading: false,
          error: error instanceof Error ? error.message : String(error),
          data: null,
          meta: null,
        })
      })
  }, [path])
  useEffect(() => {
    load()
  }, [load, refreshKey])
  return { ...state, reload: load }
}

type Maybe = number | null | undefined

export const pct = (probability: Maybe): string => (probability == null ? '–' : `${Math.round(probability * 100)}%`)
export const inr = (rupees: Maybe): string => (rupees == null ? '–' : `₹${Math.round(rupees).toLocaleString('en-IN')}`)
export const num = (value: Maybe, decimals = 0): string =>
  value == null ? '–' : value.toLocaleString('en-IN', { maximumFractionDigits: decimals })

export type RiskLevel = 'critical' | 'warning' | 'ok'
export const riskLevel = (probability: number): RiskLevel =>
  probability >= 0.5 ? 'critical' : probability >= 0.2 ? 'warning' : 'ok'
export const riskWord = (probability: number): string =>
  probability >= 0.5 ? 'high risk' : probability >= 0.2 ? 'medium risk' : 'low risk'
