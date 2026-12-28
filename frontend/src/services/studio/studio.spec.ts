import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  associateCell,
  generatePath,
  getBotRun,
  getDashboard,
  getHarvest,
  getJobs,
  getMapAt,
  getMapCells,
  getReviewRegions,
  getReviewResources,
  getResourceMaps,
  getViewerResources,
  getWorlds,
  startPathBotRun,
  stopBotRun,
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

  it('requests the harvesting jobs', async () => {
    const fetchMock = stubFetch(ok(['Alchimiste']))
    await getJobs()
    expect(fetchMock).toHaveBeenCalledWith('/api/viewer/jobs', {
      headers: { 'Content-Type': 'application/json' },
    })
  })

  it('requests the resources filtered by job', async () => {
    const fetchMock = stubFetch(ok([]))
    await getViewerResources('Mineur')
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/viewer/resources?job=Mineur')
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

  it('requests the current bot run', async () => {
    const fetchMock = stubFetch(ok({ state: 'idle' }))
    await getBotRun()
    expect(fetchMock).toHaveBeenCalledWith('/api/bot/runs/current', {
      headers: { 'Content-Type': 'application/json' },
    })
  })

  it('posts the path generation with the world and the selected item ids', async () => {
    const fetchMock = stubFetch(ok({ maps: [], step_count: 0, map_count: 0, resource_count: 0 }))
    await generatePath(3, [5, 6])
    expect(fetchMock).toHaveBeenCalledWith('/api/path', {
      headers: { 'Content-Type': 'application/json' },
      method: 'POST',
      body: JSON.stringify({ world: 3, item_ids: [5, 6] }),
    })
  })

  it('posts the path-mode bot run with the steps and the global item ids', async () => {
    const fetchMock = stubFetch(ok({ state: 'running' }))
    const path = [
      {
        map_id: 10,
        world_map: 1,
        pos_x: 2,
        pos_y: 3,
        item_ids: [5],
        is_waypoint: true,
        direction: 'north' as const,
      },
      {
        map_id: 11,
        world_map: 1,
        pos_x: 2,
        pos_y: 2,
        item_ids: [5],
        is_waypoint: false, // walk pass-through holding bonus resources
        direction: null,
      },
    ]
    await startPathBotRun(path, [5])
    expect(fetchMock).toHaveBeenCalledWith('/api/bot/runs', {
      headers: { 'Content-Type': 'application/json' },
      method: 'POST',
      body: JSON.stringify({ path, item_ids: [5] }),
    })
  })

  it('posts the bot run stop without a body', async () => {
    const fetchMock = stubFetch(ok({ state: 'stopping' }))
    await stopBotRun()
    expect(fetchMock).toHaveBeenCalledWith('/api/bot/runs/stop', {
      headers: { 'Content-Type': 'application/json' },
      method: 'POST',
    })
  })

  it('propagates apiRequest errors with status and body', async () => {
    stubFetch({ ok: false, status: 404, statusText: 'Not Found', text: async () => 'nope' })
    await expect(getDashboard()).rejects.toThrow('404: nope')
  })
})
