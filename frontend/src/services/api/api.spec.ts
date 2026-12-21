import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiGet } from './api'

type StubResponse = {
  ok: boolean
  status?: number
  statusText?: string
  json?: () => Promise<unknown>
  text?: () => Promise<string>
}

function stubFetch(response: StubResponse) {
  const fetchMock = vi
    .fn<(path: string, init?: unknown) => Promise<StubResponse>>()
    .mockResolvedValue(response)
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

describe('apiGet', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('returns parsed JSON for a successful response', async () => {
    const fetchMock = stubFetch({ ok: true, json: async () => ({ worlds: 3 }) })

    await expect(apiGet<{ worlds: number }>('/api/dashboard')).resolves.toEqual({ worlds: 3 })
    expect(fetchMock).toHaveBeenCalledWith('/api/dashboard', {
      headers: { 'Content-Type': 'application/json' },
    })
  })

  it('throws with status and body when the response is not ok', async () => {
    stubFetch({ ok: false, status: 500, statusText: 'Server Error', text: async () => 'boom' })

    await expect(apiGet('/api/dashboard')).rejects.toThrow('500: boom')
  })

  it('falls back to statusText when the error body is empty', async () => {
    stubFetch({ ok: false, status: 404, statusText: 'Not Found', text: async () => '' })

    await expect(apiGet('/api/nope')).rejects.toThrow('404: Not Found')
  })

  it('spreads init after the default headers, like the old api() helper', async () => {
    const fetchMock = stubFetch({ ok: true, json: async () => ({ old: null, new: 42 }) })

    await apiGet('/api/review/maps/7/cells/12/associate', {
      method: 'POST',
      body: JSON.stringify({ item_id: 311 }),
    })
    expect(fetchMock).toHaveBeenCalledWith('/api/review/maps/7/cells/12/associate', {
      headers: { 'Content-Type': 'application/json' },
      method: 'POST',
      body: JSON.stringify({ item_id: 311 }),
    })
  })
})
