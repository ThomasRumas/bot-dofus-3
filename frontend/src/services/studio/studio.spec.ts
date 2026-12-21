import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  associateCell,
  getDashboard,
  getHarvest,
  getMapAt,
  getMapCells,
  getReviewRegions,
  getReviewResources,
  getResourceMaps,
  getViewerResources,
  getWorlds,
} from './studio'

type StubResponse = {
  ok: boolean
  status?: number
  statusText?: string
  json?: () => Promise<unknown>
  text?: () => Promise<string>
}

function stubFetch(response: StubResponse) {
  const fetchMock = vi
    .fn<(path: string, init?: RequestInit) => Promise<StubResponse>>()
    .mockResolvedValue(response)
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const ok = (body: unknown) => ({ ok: true, json: async () => body })

describe('studio service', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('requests the dashboard rows', async () => {
    const fetchMock = stubFetch(ok([{ item_id: 1 }]))
    await getDashboard()
    expect(fetchMock).toHaveBeenCalledWith('/api/dashboard', {
      headers: { 'Content-Type': 'application/json' },
    })
  })

  it('requests the viewer worlds and resources', async () => {
    const fetchMock = stubFetch(ok([]))
    await getWorlds()
    await getViewerResources()
    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      '/api/viewer/worlds',
      '/api/viewer/resources',
    ])
  })

  it('requests harvest positions of one world', async () => {
    const fetchMock = stubFetch(ok([]))
    await getHarvest(3)
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/viewer/harvest/3')
  })

  it('requests the map at a world coordinate', async () => {
    const fetchMock = stubFetch(ok({ map_id: 1 }))
    await getMapAt(1, 2, 3)
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/viewer/map-at?world=1&x=2&y=3')
  })

  it('requests the review resources and regions', async () => {
    const fetchMock = stubFetch(ok([]))
    await getReviewResources()
    await getReviewRegions()
    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      '/api/review/resources',
      '/api/review/regions',
    ])
  })

  it('requests a resource maps list with and without the region filter', async () => {
    const fetchMock = stubFetch(ok([]))
    await getResourceMaps(5)
    await getResourceMaps(5, 2)
    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      '/api/review/resources/5/maps',
      '/api/review/resources/5/maps?region=2',
    ])
  })

  it('requests the cells of one map', async () => {
    const fetchMock = stubFetch(ok({ cells: [], farm_cells: [] }))
    await getMapCells(9)
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/review/maps/9/cells')
  })

  it('posts the cell association with only the item id, like the old app', async () => {
    const fetchMock = stubFetch(ok({ old: null, new: null, superseded: [] }))
    await associateCell(9, 12, 5)
    expect(fetchMock).toHaveBeenCalledWith('/api/review/maps/9/cells/12/associate', {
      headers: { 'Content-Type': 'application/json' },
      method: 'POST',
      body: JSON.stringify({ item_id: 5 }),
    })
  })

  it('propagates apiGet errors with status and body', async () => {
    stubFetch({ ok: false, status: 404, statusText: 'Not Found', text: async () => 'nope' })
    await expect(getDashboard()).rejects.toThrow('404: nope')
  })
})
