import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiRequest } from './api'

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

describe('apiRequest', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('returns parsed JSON for a successful response', async () => {
    const fetchMock = stubFetch({ ok: true, json: async () => ({ worlds: 3 }) })

    await expect(apiRequest<{ worlds: number }>('/api/dashboard')).resolves.toEqual({ worlds: 3 })
    expect(fetchMock).toHaveBeenCalledWith('/api/dashboard', {
      headers: { 'Content-Type': 'application/json' },
    })
  })

  it('throws with status and body when the response is not ok', async () => {
    stubFetch({ ok: false, status: 500, statusText: 'Server Error', text: async () => 'boom' })

    await expect(apiRequest('/api/dashboard')).rejects.toThrow('500: boom')
  })

  it('falls back to statusText when the error body is empty', async () => {
    stubFetch({ ok: false, status: 404, statusText: 'Not Found', text: async () => '' })

    await expect(apiRequest('/api/nope')).rejects.toThrow('404: Not Found')
  })

  it('spreads init after the default headers, like the old api() helper', async () => {
    const fetchMock = stubFetch({ ok: true, json: async () => ({ old: null, new: 42 }) })

    await apiRequest('/api/review/maps/7/cells/12/associate', {
      method: 'POST',
      body: JSON.stringify({ item_id: 311 }),
    })
    expect(fetchMock).toHaveBeenCalledWith('/api/review/maps/7/cells/12/associate', {
      headers: { 'Content-Type': 'application/json' },
      method: 'POST',
      body: JSON.stringify({ item_id: 311 }),
    })
  })

  it('exposes status and the FastAPI detail on ApiError', async () => {
    const detail = 'none of the selected resources has a harvest position in world 1'
    stubFetch({ ok: false, status: 422, text: async () => JSON.stringify({ detail }) })

    const error = await apiRequest('/api/path').catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 422,
      detail,
      message: `422: ${JSON.stringify({ detail })}`,
    })
  })

  it('leaves detail null when the error body is not a JSON detail envelope', async () => {
    stubFetch({ ok: false, status: 500, statusText: 'Server Error', text: async () => '<html>' })

    const error = await apiRequest('/api/dashboard').catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).detail).toBeNull()
  })
})
