export const RUNTIME_URL =
  import.meta.env.VITE_RUNTIME_URL || 'http://127.0.0.1:8080'
export const CONTROL_PLANE_URL =
  import.meta.env.VITE_CONTROL_PLANE_URL || 'http://127.0.0.1:8090'

export async function apiFetch<T>(
  url: string,
  options?: RequestInit,
): Promise<{ status: number; ok: boolean; data: T }> {
  const res = await fetch(url, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(options?.headers || {}),
    },
  })
  const text = await res.text()
  let data: unknown
  try {
    data = text ? JSON.parse(text) : {}
  } catch {
    data = { detail: text || `HTTP ${res.status}` }
  }
  return { status: res.status, ok: res.ok, data: data as T }
}
