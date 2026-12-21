/** Typed fetch wrapper for the FastAPI studio API — TS port of the old static app's `api()` helper. */

export async function apiGet<T>(path: string, init?: RequestInit): Promise<T> {
  // Spread after headers, like the old app: an init with its own headers replaces the default.
  const response = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...init })
  if (!response.ok) {
    const body = (await response.text().catch(() => '')) || response.statusText
    throw new Error(`${response.status}: ${body}`)
  }
  return (await response.json()) as T
}
