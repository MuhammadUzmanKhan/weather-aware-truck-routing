import type { HeatmapResponse, LngLat, Place, PlanRequest, PlanResponse } from './types'

const API_BASE = import.meta.env.VITE_API_BASE ?? ''

export class ApiError extends Error {}

function describe(body: unknown, status: number): string {
  if (body && typeof body === 'object') {
    const obj = body as Record<string, unknown>
    if (typeof obj.error === 'string') return obj.error
    // DRF validation errors: { field: ["message"] } (possibly nested)
    const flat = (value: unknown, prefix: string): string[] =>
      Array.isArray(value)
        ? value.flatMap((v) => flat(v, prefix))
        : value && typeof value === 'object'
          ? Object.entries(value).flatMap(([k, v]) => flat(v, k === 'non_field_errors' ? prefix : k))
          : [`${prefix.replace(/_/g, ' ')}: ${String(value)}`]
    const messages = flat(obj, 'request')
    if (messages.length) return messages.join(' · ')
  }
  return `Request failed (${status})`
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...init?.headers },
    })
  } catch {
    throw new ApiError('Cannot reach the server. Check your connection and try again.')
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(describe(body, response.status))
  return body as T
}

export async function geocode(query: string, signal?: AbortSignal): Promise<Place[]> {
  const data = await request<{ results: Place[] }>(`/api/geocode?q=${encodeURIComponent(query)}`, { signal })
  return data.results
}

export function planRoutes(body: PlanRequest, signal?: AbortSignal): Promise<PlanResponse> {
  return request('/api/plan', { method: 'POST', body: JSON.stringify(body), signal })
}

export function fetchHeatmap(
  routes: LngLat[][],
  departure: string,
  loadLbs: number,
  signal?: AbortSignal,
): Promise<HeatmapResponse> {
  // The corridor only needs the rough route shape; thin the lines to keep the request small.
  const thin = routes.map((line) => {
    const step = Math.max(1, Math.floor(line.length / 400))
    const out = line.filter((_, i) => i % step === 0)
    if (out[out.length - 1] !== line[line.length - 1]) out.push(line[line.length - 1])
    return out
  })
  return request('/api/heatmap', {
    method: 'POST',
    body: JSON.stringify({ routes: thin, departure, load_lbs: loadLbs }),
    signal,
  })
}
