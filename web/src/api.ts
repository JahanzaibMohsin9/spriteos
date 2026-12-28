export const RUNTIME_URL =
  import.meta.env.VITE_RUNTIME_URL || 'http://127.0.0.1:8080'
export const CONTROL_PLANE_URL =
  import.meta.env.VITE_CONTROL_PLANE_URL || 'http://127.0.0.1:8090'

export async function apiFetch<T>(
  url: string,
  options?: RequestInit,
): Promise<{ status: number; data: T }> {
  const res = await fetch(url, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(options?.headers || {}),
    },
  })
  const data = (await res.json()) as T
  return { status: res.status, data }
}
