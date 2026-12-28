/** Typed fetch wrapper for the FastAPI studio API — TS port of the old static app's `api()` helper. */

function parseDetail(body: string): string | null {
  try {
    const parsed = JSON.parse(body) as { detail?: unknown }
    return typeof parsed.detail === 'string' ? parsed.detail : null
  } catch {
    return null
  }
}

/**
 * Non-OK API response. Keeps the old "status: body" message for logs and existing
 * assertions, and exposes the FastAPI {"detail": "..."} envelope so callers can
 * present it without parsing transport text.
 */
export class ApiError extends Error {
  readonly status: number
  /** String detail of a JSON error body; null when the body is not JSON or has no string detail. */
  readonly detail: string | null

  constructor(status: number, body: string) {
    super(`${status}: ${body}`)
    this.name = 'ApiError'
    this.status = status
    this.detail = parseDetail(body)
  }
}

export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  // Spread after headers, like the old app: an init with its own headers replaces the default.
  const response = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...init })
  if (!response.ok) {
    const body = (await response.text().catch(() => '')) || response.statusText
    throw new ApiError(response.status, body)
  }
  return (await response.json()) as T
}
