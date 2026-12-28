import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { enableAutoUnmount, mount } from '@vue/test-utils'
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
import { createMemoryHistory, createRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import { ApiError } from '@/services/api/api'
import { useBotStore } from '@/stores/bot/bot'
import BotView from './BotView.vue'

vi.mock('@/services/studio/studio')
vi.mock('vue-sonner', () => {
  type ToastFn = (message: string, options?: { duration?: number }) => void
  const toastFn = () => vi.fn<ToastFn>()
  return {
    toast: { success: toastFn(), error: toastFn(), info: toastFn(), warning: toastFn() },
  }
})

const runMock = vi.mocked(getBotRun)
const jobsMock = vi.mocked(getJobs)
const worldsMock = vi.mocked(getWorlds)
const resourcesMock = vi.mocked(getViewerResources)
const generateMock = vi.mocked(generatePath)
const startMock = vi.mocked(startPathBotRun)
const stopMock = vi.mocked(stopBotRun)
const toastSuccessMock = vi.mocked(toast.success)
const toastErrorMock = vi.mocked(toast.error)

const jobs = ['Alchimiste', 'Mineur']

const worlds: WorldView[] = [
  {
    id: 2,
    name: 'Incarnam',
    originX: 0,
    originY: 0,
    cellW: 1,
    cellH: 1,
    width: null,
    height: null,
    maxZoom: 5,
    tileSize: 32,
  },
  {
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
  },
]

const resources: ViewerResource[] = [
  { item_id: 5, name: 'Herbe mock', level: 1, job: 'Mineur', icon: 5 },
  { item_id: 6, name: 'Bois de charme', level: 1, job: 'Mineur', icon: 6 },
]

const stepA: PathStep = {
  map_id: 10,
  world_map: 100,
  pos_x: 2,
  pos_y: 3,
  item_ids: [5],
  is_waypoint: true,
  direction: 'north',
}
const stepB: PathStep = {
  map_id: 11,
  world_map: 101,
  pos_x: 2,
  pos_y: 2,
  item_ids: [5, 6],
  is_waypoint: false, // walk pass-through holding bonus resources
  direction: null,
}
// Counts deliberately differ from what the steps imply (1 step over 2 entries,
// 7 resources) so the subtitle assertions prove the counts render as sent.
const route: PathRoute = { maps: [stepA, stepB], step_count: 1, map_count: 2, resource_count: 7 }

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

enableAutoUnmount(afterEach)

async function mountView() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useBotStore()
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { template: '<div />' } }],
  })
  const wrapper = mount(BotView, { global: { plugins: [pinia, router] } })
  return { wrapper, store }
}

// Job + zone + selection are the three inputs of Generate; set them through the store actions
// (reka-ui dropdowns are not driven in jsdom, matching the existing view specs).
async function readyToGenerate(store: ReturnType<typeof useBotStore>) {
  await store.setJob('Mineur')
  store.toggleResource(5, true)
  store.toggleResource(6, true)
  store.setWorld(1)
  await nextTick() // flush the DOM so the (still-disabled) Generate button becomes clickable
}

describe('BotView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    jobsMock.mockResolvedValue(jobs)
    worldsMock.mockResolvedValue(worlds)
    resourcesMock.mockResolvedValue(resources)
    runMock.mockResolvedValue(runInfo())
  })

  it('renders the launch form, the flat sorted zones and an idle run on load', async () => {
    const { wrapper, store } = await mountView()

    await vi.waitFor(() => expect(store.jobs).toEqual(jobs))
    await vi.waitFor(() =>
      expect(store.worlds.map((w) => w.name)).toEqual(['Incarnam', 'Monde des Douze']),
    )
    expect(wrapper.text()).toContain('Build a harvest route')
    expect(wrapper.text()).toContain('Up to 30 harvest steps, one zone')
    // No job picked yet: the resource list asks for one, generate + start are out of reach.
    expect(wrapper.get('[data-testid="resource-list"]').text()).toContain('Select a job first.')
    expect(wrapper.get('[data-testid="generate-button"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="path-list"]').exists()).toBe(false)
    // Page load fetches the current run: an idle run shows immediately, stop stays disabled.
    expect(wrapper.get('[data-testid="run-state"]').text()).toBe('idle')
    expect(wrapper.get('[data-testid="stop-button"]').attributes('disabled')).toBeDefined()
  })

  it('fills the resource checkbox list with the selected job resources', async () => {
    const { wrapper, store } = await mountView()
    await vi.waitFor(() => expect(store.jobs).toEqual(jobs))

    await store.setJob('Mineur')

    expect(resourcesMock).toHaveBeenCalledWith('Mineur')
    await vi.waitFor(() => expect(wrapper.text()).toContain('Herbe mock'))
    expect(wrapper.text()).toContain('Bois de charme')
    expect(wrapper.get('[data-testid="selection-count"]').text()).toBe('0 selected')
  })

  it('filters the resource list by name', async () => {
    const { wrapper, store } = await mountView()
    await store.setJob('Mineur')
    await vi.waitFor(() => expect(wrapper.text()).toContain('Bois de charme'))

    // Select one resource before filtering; the selection survives the filter.
    await wrapper.get('[data-item="5"]').trigger('click')

    await wrapper.get('#bot-resource-filter').setValue('bois')
    // The filtered list only shows matches; selected names may still appear in the mix card.
    expect(wrapper.get('[data-testid="resource-list"]').text()).toContain('Bois de charme')
    expect(wrapper.get('[data-testid="resource-list"]').text()).not.toContain('Herbe mock')

    // No match: empty state, selection untouched.
    await wrapper.get('#bot-resource-filter').setValue('zzz')
    expect(wrapper.get('[data-testid="resource-list"]').text()).toContain(
      'No resources match the filter.',
    )
    expect(wrapper.get('[data-testid="selection-count"]').text()).toBe('1 selected')
  })

  it('selects several resources without a cap', async () => {
    const { wrapper, store } = await mountView()
    await store.setJob('Mineur')
    await vi.waitFor(() => expect(wrapper.find('[data-item="5"]').exists()).toBe(true))

    await wrapper.get('[data-item="5"]').trigger('click')
    await wrapper.get('[data-item="6"]').trigger('click')

    // No cap on the selection (the 30-step route cap is the only guardrail).
    expect(store.selected).toEqual([5, 6])
    expect(wrapper.get('[data-testid="selection-count"]').text()).toBe('2 selected')
  })

  it('shows the empty states of a job with no resources', async () => {
    resourcesMock.mockResolvedValue([])
    const { wrapper, store } = await mountView()
    await store.setJob('Mineur')

    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="resource-list"]').text()).toContain(
        'No resources available.',
      ),
    )
  })

  it('gates Generate on zone + selection, then previews the path', async () => {
    generateMock.mockResolvedValue(route)
    const { wrapper, store } = await mountView()
    await store.setJob('Mineur')
    store.toggleResource(5, true)
    await vi.waitFor(() => expect(wrapper.find('[data-item="5"]').exists()).toBe(true))

    // Selection without a zone: still disabled.
    expect(wrapper.get('[data-testid="generate-button"]').attributes('disabled')).toBeDefined()

    store.setWorld(1)
    await nextTick()
    await wrapper.get('[data-testid="generate-button"]').trigger('click')

    await vi.waitFor(() => expect(generateMock).toHaveBeenCalledWith(1, [5]))
    await vi.waitFor(() => expect(wrapper.find('[data-testid="path-list"]').exists()).toBe(true))
    expect(wrapper.get('[data-testid="path-count"]').text()).toBe(
      'Monde des Douze · 1 step · 2 maps · 7 resources',
    )

    // Canvas tiles: one per map, in order, labelled with the zone-map coordinates
    // (what the player reads off the game); identity/coords, held resources and the
    // direction to the next map live in the tile title.
    const steps = wrapper.findAll('[data-testid="path-step"]')
    expect(steps).toHaveLength(2)
    expect(steps[0]!.text()).toContain('2,3')
    expect(steps[0]!.text()).toContain('START')
    expect(steps[1]!.text()).toContain('2,2')
    expect(steps[1]!.text()).toContain('FINISH')
    expect(steps[0]!.attributes('title')).toContain('Map 10 (world map 100 · 2, 3)')
    expect(steps[0]!.attributes('title')).toContain('Holds: Herbe mock')
    expect(steps[0]!.attributes('title')).toContain('Next: north')
    expect(steps[1]!.attributes('title')).toContain('Holds: Herbe mock, Bois de charme')
    expect(steps[1]!.attributes('title')).toContain('End of path')
    // Tiles holding resources get the mint harvest fill.
    expect(steps[0]!.classes().join(' ')).toContain('bg-mint-soft')

    // Preview stats: map count, resource count and the validated marker.
    const stats = wrapper.get('[data-testid="path-stats"]')
    expect(stats.text()).toContain('2 maps')
    expect(stats.text()).toContain('1 resource')
    expect(stats.text()).toContain('Path validated')
  })

  it('toasts the 422 detail verbatim when path generation fails', async () => {
    const detail = 'none of the selected resources has a harvest position in world 1'
    generateMock.mockRejectedValue(new ApiError(422, JSON.stringify({ detail })))
    const { wrapper, store } = await mountView()
    await readyToGenerate(store)

    await wrapper.get('[data-testid="generate-button"]').trigger('click')

    await vi.waitFor(() => expect(toastErrorMock).toHaveBeenCalledWith(detail, { duration: 3500 }))
    // The failed generation leaves no path: Start stays out of reach.
    expect(wrapper.find('[data-testid="path-list"]').exists()).toBe(false)
  })

  it('starts the path run from the preview and posts the path-mode body', async () => {
    generateMock.mockResolvedValue(route)
    startMock.mockResolvedValue(runInfo({ state: 'running', map_x: 2, map_y: 3 }))
    const { wrapper, store } = await mountView()
    await readyToGenerate(store)

    // Start is visible but disabled until a path exists.
    expect(wrapper.get('[data-testid="start-button"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-testid="generate-button"]').trigger('click')
    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="start-button"]').attributes('disabled')).toBeUndefined(),
    )
    // The first map's identity sits next to Start: the user knows where to stand.
    expect(wrapper.get('[data-testid="first-map"]').text()).toContain('Stand on map 10')

    await wrapper.get('[data-testid="start-button"]').trigger('click')

    await vi.waitFor(() => expect(startMock).toHaveBeenCalledWith(route.maps, [5, 6]))
    expect(toastSuccessMock).toHaveBeenCalledWith('Path run started', { duration: 3500 })
    await vi.waitFor(() => expect(wrapper.get('[data-testid="run-state"]').text()).toBe('running'))
    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="stop-button"]').attributes('disabled')).toBeUndefined(),
    )
  })

  it('clears the generated path when job, zone or selection changes', async () => {
    generateMock.mockResolvedValue(route)
    const { wrapper, store } = await mountView()
    await readyToGenerate(store)
    await wrapper.get('[data-testid="generate-button"]').trigger('click')
    await vi.waitFor(() => expect(wrapper.find('[data-testid="path-list"]').exists()).toBe(true))

    // Selection change invalidates the path (Start goes away with the preview).
    store.toggleResource(5, false)
    expect(store.path).toBeNull()
    await nextTick()
    expect(wrapper.find('[data-testid="path-list"]').exists()).toBe(false)

    await readyToGenerate(store)
    await wrapper.get('[data-testid="generate-button"]').trigger('click')
    await vi.waitFor(() => expect(wrapper.find('[data-testid="path-list"]').exists()).toBe(true))

    // Zone change invalidates it too.
    store.setWorld(2)
    expect(store.path).toBeNull()

    // A new job drops the selection AND the path.
    await readyToGenerate(store)
    await store.setJob('Alchimiste')
    expect(store.selected).toEqual([])
    expect(store.path).toBeNull()
  })

  it('toasts the 409 detail and shows the active run when a launch hits a conflict', async () => {
    generateMock.mockResolvedValue(route)
    runMock
      .mockResolvedValueOnce(runInfo())
      .mockResolvedValue(runInfo({ state: 'running', map_x: 1, map_y: 2 }))
    startMock.mockRejectedValue(new ApiError(409, '{"detail":"a harvest run is already active"}'))
    const { wrapper, store } = await mountView()
    await readyToGenerate(store)
    await wrapper.get('[data-testid="generate-button"]').trigger('click')
    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="start-button"]').attributes('disabled')).toBeUndefined(),
    )
    const runsBefore = runMock.mock.calls.length

    await wrapper.get('[data-testid="start-button"]').trigger('click')

    await vi.waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('a harvest run is already active', {
        duration: 3500,
      }),
    )
    // The failed launch re-fetched the current run so the active one stays visible.
    expect(runMock.mock.calls.length).toBe(runsBefore + 1)
    expect(wrapper.get('[data-testid="stop-button"]').attributes('disabled')).toBeUndefined()
  })

  it('stops the active run through the stop button', async () => {
    runMock.mockResolvedValue(runInfo({ state: 'running', map_x: 2, map_y: 3 }))
    stopMock.mockResolvedValue(
      runInfo({
        state: 'stopped',
        map_x: 2,
        map_y: 3,
        result: { available: 10, harvested: 4, rounds: 1 },
      }),
    )
    const { wrapper } = await mountView()
    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="stop-button"]').attributes('disabled')).toBeUndefined(),
    )

    await wrapper.get('[data-testid="stop-button"]').trigger('click')

    expect(stopMock).toHaveBeenCalledWith()
    await vi.waitFor(() =>
      expect(toastSuccessMock).toHaveBeenCalledWith('Stop requested', { duration: 3500 }),
    )
    await vi.waitFor(() => expect(wrapper.get('[data-testid="run-state"]').text()).toBe('stopped'))
    expect(wrapper.get('[data-testid="run-result"]').text()).toContain(
      'Harvested 4/10 over 1 round',
    )
    expect(wrapper.get('[data-testid="stop-button"]').attributes('disabled')).toBeDefined()
  })

  it('re-enables Start after a terminal stop and launches a fresh run', async () => {
    generateMock.mockResolvedValue(route)
    // The run starts idle (beforeEach default); the launch below flips it to running.
    startMock.mockResolvedValue(runInfo({ state: 'running', map_x: 2, map_y: 3 }))
    stopMock.mockResolvedValue(
      runInfo({
        state: 'stopped',
        map_x: 2,
        map_y: 3,
        result: { available: 10, harvested: 4, rounds: 1 },
      }),
    )
    const { wrapper, store } = await mountView()
    await readyToGenerate(store)
    await wrapper.get('[data-testid="generate-button"]').trigger('click')
    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="start-button"]').attributes('disabled')).toBeUndefined(),
    )

    await wrapper.get('[data-testid="start-button"]').trigger('click')
    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="stop-button"]').attributes('disabled')).toBeUndefined(),
    )
    // Start is disabled while the run is active.
    expect(wrapper.get('[data-testid="start-button"]').attributes('disabled')).toBeDefined()

    await wrapper.get('[data-testid="stop-button"]').trigger('click')
    await vi.waitFor(() => expect(wrapper.get('[data-testid="run-state"]').text()).toBe('stopped'))
    expect(wrapper.get('[data-testid="stop-button"]').attributes('disabled')).toBeDefined()
    // Terminal stop: the path survives, Start is enabled again and relaunches a run.
    const startButton = wrapper.get('[data-testid="start-button"]')
    expect(startButton.attributes('disabled')).toBeUndefined()
    await startButton.trigger('click')
    await vi.waitFor(() => expect(startMock).toHaveBeenCalledTimes(2))
    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="stop-button"]').attributes('disabled')).toBeUndefined(),
    )
  })

  it('toasts the detail when a stop hits 409 (no active run)', async () => {
    runMock.mockResolvedValue(runInfo({ state: 'running', map_x: 2, map_y: 3 }))
    stopMock.mockRejectedValue(new ApiError(409, '{"detail":"no harvest run is active"}'))
    const { wrapper } = await mountView()
    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="stop-button"]').attributes('disabled')).toBeUndefined(),
    )
    const runsBefore = runMock.mock.calls.length

    await wrapper.get('[data-testid="stop-button"]').trigger('click')

    await vi.waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('no harvest run is active', {
        duration: 3500,
      }),
    )
    expect(runMock.mock.calls.length).toBe(runsBefore + 1)
  })

  it('shows the path progress of a running path run', async () => {
    runMock.mockResolvedValue(
      runInfo({
        state: 'running',
        map_x: 2,
        map_y: 2,
        map_id: 11,
        map_index: 2,
        map_count: 5,
      }),
    )
    const { wrapper } = await mountView()

    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="run-progress"]').text().replace(/\s+/g, ' ')).toBe(
        'Map 2/5 — map 11 (2, 2)',
      ),
    )
  })

  it('shows the result of a completed run', async () => {
    runMock.mockResolvedValue(
      runInfo({
        state: 'completed',
        result: { available: 10, harvested: 8, rounds: 2 },
      }),
    )
    const { wrapper } = await mountView()

    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="run-state"]').text()).toBe('completed'),
    )
    expect(wrapper.get('[data-testid="run-result"]').text()).toContain(
      'Harvested 8/10 over 2 rounds.',
    )
  })

  it('shows the error of a failed run', async () => {
    runMock.mockResolvedValue(runInfo({ state: 'error', error: 'OCR exploded' }))
    const { wrapper } = await mountView()

    await vi.waitFor(() => expect(wrapper.get('[data-testid="run-state"]').text()).toBe('error'))
    expect(wrapper.get('[data-testid="run-error"]').text()).toBe('OCR exploded')
  })

  it('toasts and stays usable when the jobs fail to load', async () => {
    jobsMock.mockRejectedValue(new Error('500: boom'))
    const { wrapper } = await mountView()

    await vi.waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('500: boom', { duration: 3500 }),
    )
    expect(wrapper.get('[data-testid="generate-button"]').attributes('disabled')).toBeDefined()
  })

  it('toasts a failed run poll reported by the store and clears it', async () => {
    const { wrapper, store } = await mountView()
    await vi.waitFor(() => expect(store.jobs).toEqual(jobs))

    store.pollError = new Error('503')
    await nextTick()

    await vi.waitFor(() => expect(toastErrorMock).toHaveBeenCalledWith('503', { duration: 3500 }))
    expect(store.pollError).toBeNull()
    expect(wrapper.text()).toContain('Build a harvest route') // still usable
  })

  it('stops polling for good when the view unmounts', async () => {
    runMock.mockResolvedValue(runInfo({ state: 'running', map_x: 2, map_y: 3 }))
    const { wrapper, store } = await mountView()
    await vi.waitFor(() => expect(wrapper.get('[data-testid="run-state"]').text()).toBe('running'))
    const setMountedSpy = vi.spyOn(store, 'setViewMounted')

    await wrapper.unmount()

    expect(setMountedSpy).toHaveBeenCalledWith(false)
  })
})
