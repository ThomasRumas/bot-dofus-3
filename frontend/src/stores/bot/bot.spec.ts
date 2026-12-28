import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import {
  generatePath,
  getBotRun,
  getJobs,
  getViewerResources,
  getWorlds,
  startPathBotRun,
  stopBotRun,
  type HarvestRunInfo,
  type PathRoute,
  type PathStep,
  type ViewerResource,
  type WorldView,
} from '@/services/studio/studio'
import { BOT_POLL_MS, isRunActive, useBotStore } from './bot'

vi.mock('@/services/studio/studio')

const runMock = vi.mocked(getBotRun)
const jobsMock = vi.mocked(getJobs)
const worldsMock = vi.mocked(getWorlds)
const resourcesMock = vi.mocked(getViewerResources)
const generateMock = vi.mocked(generatePath)
const startMock = vi.mocked(startPathBotRun)
const stopMock = vi.mocked(stopBotRun)

function runInfo(overrides: Partial<HarvestRunInfo> = {}): HarvestRunInfo {
  return {
    state: 'idle',
    map_x: null,
    map_y: null,
    result: null,
    error: null,
    map_id: null,
    map_index: null,
    map_count: null,
    ...overrides,
  }
}

const resource: ViewerResource = {
  item_id: 5,
  name: 'Herbe mock',
  level: 1,
  job: 'Mineur',
  icon: 5,
}

const world: WorldView = {
  id: 1,
  name: 'Monde des Douze',
  originX: 0,
  originY: 0,
  cellW: 1,
  cellH: 1,
  width: null,
  height: null,
  maxZoom: 5,
  tileSize: 32,
}

const step: PathStep = {
  map_id: 10,
  world_map: 1,
  pos_x: 2,
  pos_y: 3,
  item_ids: [5],
  is_waypoint: true,
  direction: 'north',
}

const transit: PathStep = {
  map_id: 11,
  world_map: 1,
  pos_x: 3,
  pos_y: 3,
  item_ids: [],
  is_waypoint: false,
  direction: null,
}

// Counts differ from the step list (1 step over 2 entries, 7 resources) so the
// store tests prove the counts pass through from the response, not derived.
const route: PathRoute = { maps: [step, transit], step_count: 1, map_count: 2, resource_count: 7 }
const counts = { step_count: 1, map_count: 2, resource_count: 7 }

describe('bot store', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.useFakeTimers()
    setActivePinia(createPinia())
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('loads the harvesting jobs for the job select', async () => {
    jobsMock.mockResolvedValue(['Alchimiste', 'Mineur'])
    const store = useBotStore()

    await store.loadJobs()

    expect(store.jobs).toEqual(['Alchimiste', 'Mineur'])
  })

  it('loads the visible worlds sorted by name (flat zone list)', async () => {
    worldsMock.mockResolvedValue([
      { ...world, id: 2, name: 'Incarnam' },
      { ...world, id: 1, name: 'Monde des Douze' },
      { ...world, id: 3, name: 'Amakna' },
    ])
    const store = useBotStore()

    await store.loadWorlds()

    expect(store.worlds.map((w) => w.name)).toEqual(['Amakna', 'Incarnam', 'Monde des Douze'])
  })

  it('setJob loads the resources filtered by the job and clears selection + path', async () => {
    resourcesMock.mockResolvedValue([resource])
    const store = useBotStore()
    store.selected = [6]
    store.path = [step]
    store.pathCounts = counts

    await store.setJob('Mineur')

    expect(resourcesMock).toHaveBeenCalledWith('Mineur')
    expect(store.resources).toEqual([resource])
    expect(store.selected).toEqual([])
    expect(store.path).toBeNull()
    expect(store.pathCounts).toBeNull()
  })

  it('setJob propagates resource-load errors to the caller', async () => {
    resourcesMock.mockRejectedValue(new Error('500: boom'))
    const store = useBotStore()

    await expect(store.setJob('Mineur')).rejects.toThrow('500')
  })

  it('setWorld drops the generated path', async () => {
    const store = useBotStore()
    store.path = [step]
    store.pathCounts = counts

    store.setWorld(1)

    expect(store.world).toBe(1)
    expect(store.path).toBeNull()
    expect(store.pathCounts).toBeNull()
  })

  it('toggleResource drops the generated path', () => {
    const store = useBotStore()
    store.path = [step]
    store.pathCounts = counts

    store.toggleResource(5, true)

    expect(store.selected).toEqual([5])
    expect(store.path).toBeNull()
    expect(store.pathCounts).toBeNull()
  })

  it('generatePath posts the world + selection and stores the route + counts', async () => {
    generateMock.mockResolvedValue(route)
    const store = useBotStore()
    store.setWorld(1)
    store.selected = [5, 6]

    await store.generatePath()

    expect(generateMock).toHaveBeenCalledWith(1, [5, 6])
    expect(store.path).toEqual(route.maps)
    expect(store.pathCounts).toEqual(counts)
  })

  it('generatePath propagates errors and keeps the path empty', async () => {
    generateMock.mockRejectedValue(new Error('422: {"detail":"no positions"}'))
    const store = useBotStore()
    store.setWorld(1)
    store.selected = [5]

    await expect(store.generatePath()).rejects.toThrow('422')
    expect(store.path).toBeNull()
    expect(store.pathCounts).toBeNull()
  })

  it('generatePath does nothing without a zone or a selection', async () => {
    const store = useBotStore()
    store.selected = [5]
    await store.generatePath() // no zone
    expect(generateMock).not.toHaveBeenCalled()

    store.setWorld(1)
    store.selected = []
    await store.generatePath() // no selection
    expect(generateMock).not.toHaveBeenCalled()
  })

  it('drops a route that resolves after the zone changed mid-flight', async () => {
    let resolveRoute: (route: PathRoute) => void = () => {}
    generateMock.mockImplementationOnce(
      () => new Promise<PathRoute>((resolve) => (resolveRoute = resolve)),
    )
    const store = useBotStore()
    store.setWorld(1)
    store.selected = [5]
    const generating = store.generatePath() // in flight for world 1

    store.setWorld(2) // the zone changed while the request was in flight
    resolveRoute(route)
    await generating

    expect(store.path).toBeNull() // the late world-1 route must not resurrect
    expect(store.pathCounts).toBeNull()
  })

  it('startPath posts the path + selection and begins polling', async () => {
    startMock.mockResolvedValue(runInfo({ state: 'running', map_x: 2, map_y: 3 }))
    const store = useBotStore()
    store.path = [step]
    store.selected = [5]

    await store.startPath()

    expect(startMock).toHaveBeenCalledWith([step], [5])
    expect(store.run?.state).toBe('running')
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS)
    expect(runMock).toHaveBeenCalledTimes(1) // polling keeps the snapshot fresh
  })

  it('startPath does nothing before a path exists', async () => {
    const store = useBotStore()

    await store.startPath()

    expect(startMock).not.toHaveBeenCalled()
  })

  it('reflects the current run on load and does not poll an idle run', async () => {
    runMock.mockResolvedValue(runInfo())
    const store = useBotStore()

    await store.loadRun()

    expect(store.run?.state).toBe('idle')
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS * 3)
    expect(runMock).toHaveBeenCalledTimes(1)
  })

  it('polls the current run every BOT_POLL_MS while it is active', async () => {
    runMock.mockResolvedValue(
      runInfo({ state: 'running', map_x: 2, map_y: 3, map_id: 10, map_index: 1, map_count: 4 }),
    )
    const store = useBotStore()

    await store.loadRun()
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS * 2)

    expect(runMock).toHaveBeenCalledTimes(3) // the initial load plus two polls
    expect(store.run?.state).toBe('running')
    expect(store.run?.map_index).toBe(1)
  })

  it('stops polling once the run reaches a terminal state', async () => {
    runMock.mockResolvedValueOnce(runInfo({ state: 'running' })).mockResolvedValue(
      runInfo({
        state: 'completed',
        result: { available: 10, harvested: 8, rounds: 2 },
      }),
    )
    const store = useBotStore()

    await store.loadRun()
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS)
    expect(runMock).toHaveBeenCalledTimes(2)

    await vi.advanceTimersByTimeAsync(BOT_POLL_MS * 3)
    expect(runMock).toHaveBeenCalledTimes(2) // no further polls after the terminal state
    expect(store.run?.state).toBe('completed')
    expect(store.run?.result).toEqual({ available: 10, harvested: 8, rounds: 2 })
  })

  it('stops polling and reports the failure through pollError', async () => {
    const failure = new Error('503')
    runMock.mockResolvedValueOnce(runInfo({ state: 'running' })).mockRejectedValue(failure)
    const store = useBotStore()

    await store.loadRun()
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS)

    expect(store.pollError).toBe(failure) // the view toasts it; the store presents nothing
    const callsAfterFailure = runMock.mock.calls.length
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS * 3)
    expect(runMock).toHaveBeenCalledTimes(callsAfterFailure) // no loop after the failure
  })

  it('stops the run and keeps polling until the cooperative stop lands', async () => {
    stopMock.mockResolvedValue(runInfo({ state: 'stopping', map_x: 2, map_y: 3 }))
    runMock.mockResolvedValue(
      runInfo({
        state: 'stopped',
        map_x: 2,
        map_y: 3,
        result: { available: 1, harvested: 0, rounds: 1 },
      }),
    )
    const store = useBotStore()

    await store.stop()

    expect(stopMock).toHaveBeenCalledWith()
    expect(store.run?.state).toBe('stopping')
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS)
    expect(store.run?.state).toBe('stopped')
  })

  it('stop resolving a terminal snapshot stops polling and allows a fresh start', async () => {
    startMock.mockResolvedValue(runInfo({ state: 'running', map_x: 2, map_y: 3 }))
    const store = useBotStore()
    store.path = [step]
    store.selected = [5]
    await store.startPath()
    expect(store.run?.state).toBe('running')

    // The stop lands directly in a terminal state: the worker reached its checkpoint.
    stopMock.mockResolvedValue(
      runInfo({
        state: 'stopped',
        map_x: 2,
        map_y: 3,
        result: { available: 10, harvested: 4, rounds: 1 },
      }),
    )
    await store.stop()

    expect(store.run?.state).toBe('stopped')
    expect(isRunActive(store.run)).toBe(false)
    const pollsAfterStop = runMock.mock.calls.length
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS * 3)
    expect(runMock.mock.calls.length).toBe(pollsAfterStop) // terminal stop: no polling

    // The cycle restarts: a fresh launch posts again and arms polling anew.
    runMock.mockResolvedValue(runInfo({ state: 'running', map_x: 2, map_y: 3 }))
    await store.startPath()
    expect(startMock).toHaveBeenCalledTimes(2)
    expect(store.run?.state).toBe('running')
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS)
    expect(runMock).toHaveBeenCalledTimes(1) // polling re-armed by the fresh launch
  })

  it('clears the poll interval through stopPolling for view unmount', async () => {
    runMock.mockResolvedValue(runInfo({ state: 'running' }))
    const store = useBotStore()

    await store.loadRun()
    store.stopPolling()
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS * 2)

    expect(runMock).toHaveBeenCalledTimes(1)
  })

  it('does not resume polling when a load resolves after the view unmounted', async () => {
    let resolveRun: (info: HarvestRunInfo) => void = () => {}
    runMock.mockImplementationOnce(
      () => new Promise<HarvestRunInfo>((resolve) => (resolveRun = resolve)),
    )
    const store = useBotStore()
    const loading = store.loadRun() // in flight, resolves later

    store.setViewMounted(false) // unmount while the fetch is in flight
    resolveRun(runInfo({ state: 'running' }))
    await loading
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS * 3)

    expect(runMock).toHaveBeenCalledTimes(1) // the late resolution must not arm the poll
    expect(store.run?.state).toBe('running')
  })

  describe('isRunActive', () => {
    it('is true only while the run runs or stops', () => {
      expect(isRunActive(null)).toBe(false)
      expect(isRunActive(runInfo({ state: 'idle' }))).toBe(false)
      expect(isRunActive(runInfo({ state: 'running' }))).toBe(true)
      expect(isRunActive(runInfo({ state: 'stopping' }))).toBe(true)
      expect(isRunActive(runInfo({ state: 'stopped' }))).toBe(false)
      expect(isRunActive(runInfo({ state: 'completed' }))).toBe(false)
      expect(isRunActive(runInfo({ state: 'error' }))).toBe(false)
    })
  })
})
