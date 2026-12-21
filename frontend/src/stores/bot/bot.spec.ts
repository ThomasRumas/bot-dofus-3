import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import {
  getBotRun,
  getReviewResources,
  startBotRun,
  stopBotRun,
  type HarvestRunInfo,
  type ReviewResource,
} from '@/services/studio/studio'
import { toast } from 'vue-sonner'
import { BOT_POLL_MS, isRunActive, useBotStore } from './bot'

vi.mock('@/services/studio/studio')
vi.mock('vue-sonner', () => {
  type ToastFn = (message: string, options?: { duration?: number }) => void
  const toastFn = () => vi.fn<ToastFn>()
  return {
    toast: { success: toastFn(), error: toastFn(), info: toastFn(), warning: toastFn() },
  }
})

const runMock = vi.mocked(getBotRun)
const resourcesMock = vi.mocked(getReviewResources)
const startMock = vi.mocked(startBotRun)
const stopMock = vi.mocked(stopBotRun)
const toastErrorMock = vi.mocked(toast.error)

function runInfo(overrides: Partial<HarvestRunInfo> = {}): HarvestRunInfo {
  return { state: 'idle', map_x: null, map_y: null, result: null, error: null, ...overrides }
}

const resource: ReviewResource = {
  item_id: 5,
  name_fr: 'Herbe mock',
  name_en: 'Herb',
  level: 1,
  job: 'Gatherer',
  icon: 5,
  total: 10,
}

describe('bot store', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.useFakeTimers()
    setActivePinia(createPinia())
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('loads the review resources for the multi-select', async () => {
    resourcesMock.mockResolvedValue([resource])
    const store = useBotStore()

    await store.loadResources()

    expect(store.resources).toEqual([resource])
  })

  it('propagates resource load errors to the caller', async () => {
    resourcesMock.mockRejectedValue(new Error('500: boom'))
    const store = useBotStore()

    await expect(store.loadResources()).rejects.toThrow('500: boom')
    expect(store.resources).toEqual([])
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
    runMock.mockResolvedValue(runInfo({ state: 'running', map_x: 3, map_y: 7 }))
    const store = useBotStore()

    await store.loadRun()
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS * 2)

    expect(runMock).toHaveBeenCalledTimes(3) // the initial load plus two polls
    expect(store.run?.state).toBe('running')
  })

  it('stops polling once the run reaches a terminal state', async () => {
    runMock.mockResolvedValueOnce(runInfo({ state: 'running' })).mockResolvedValue(
      runInfo({
        state: 'completed',
        map_x: 3,
        map_y: 7,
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

  it('stops polling and toasts when a poll fails', async () => {
    runMock.mockResolvedValueOnce(runInfo({ state: 'running' })).mockRejectedValue(new Error('503'))
    const store = useBotStore()

    await store.loadRun()
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS)

    expect(toastErrorMock).toHaveBeenCalledWith('503', { duration: 3500 })
    const callsAfterFailure = runMock.mock.calls.length
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS * 3)
    expect(runMock).toHaveBeenCalledTimes(callsAfterFailure) // no loop after the failure
  })

  it('starts the run with the selected item ids and begins polling', async () => {
    startMock.mockResolvedValue(runInfo({ state: 'running', map_x: 3, map_y: 7 }))
    const store = useBotStore()
    store.selected = [5, 6]

    await store.start(3, 7)

    expect(startMock).toHaveBeenCalledWith(3, 7, [5, 6])
    expect(store.run?.state).toBe('running')
    await vi.advanceTimersByTimeAsync(BOT_POLL_MS)
    expect(runMock).toHaveBeenCalledTimes(1) // polling keeps the snapshot fresh
  })

  it('stops the run and keeps polling until the cooperative stop lands', async () => {
    stopMock.mockResolvedValue(runInfo({ state: 'stopping', map_x: 3, map_y: 7 }))
    runMock.mockResolvedValue(
      runInfo({
        state: 'stopped',
        map_x: 3,
        map_y: 7,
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
