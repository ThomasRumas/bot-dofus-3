import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount } from '@vue/test-utils'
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
const resourcesMock = vi.mocked(getReviewResources)
const startMock = vi.mocked(startBotRun)
const stopMock = vi.mocked(stopBotRun)
const toastSuccessMock = vi.mocked(toast.success)
const toastErrorMock = vi.mocked(toast.error)

const resources: ReviewResource[] = [
  {
    item_id: 5,
    name_fr: 'Herbe mock',
    name_en: 'Herb',
    level: 1,
    job: 'Gatherer',
    icon: 5,
    total: 10,
  },
  { item_id: 6, name_fr: 'Poireau', name_en: 'Leek', level: 2, job: null, icon: 6, total: 4 },
]

function runInfo(overrides: Partial<HarvestRunInfo> = {}): HarvestRunInfo {
  return { state: 'idle', map_x: null, map_y: null, result: null, error: null, ...overrides }
}

enableAutoUnmount(afterEach)

async function mountView() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useBotStore()
  const wrapper = mount(BotView, { global: { plugins: [pinia] } })
  return { wrapper, store }
}

async function fillValidCoords(wrapper: Awaited<ReturnType<typeof mountView>>['wrapper']) {
  await wrapper.get('#bot-map-x').setValue('3')
  await wrapper.get('#bot-map-y').setValue('7')
}

describe('BotView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    runMock.mockResolvedValue(runInfo())
    resourcesMock.mockResolvedValue(resources)
  })

  it('renders the launch form and reflects an idle run on load', async () => {
    const { wrapper } = await mountView()

    await vi.waitFor(() => expect(wrapper.text()).toContain('Herbe mock'))
    expect(wrapper.text()).toContain('Launch harvest')
    expect(wrapper.get('[data-testid="launch-button"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[data-testid="selection-count"]').text()).toBe('0 selected')
    // Page load fetches the current run: an idle run shows immediately, no stop button.
    expect(wrapper.get('[data-testid="run-state"]').text()).toBe('idle')
    expect(wrapper.find('[data-testid="stop-button"]').exists()).toBe(false)
  })

  it('validates the manual coordinates before launching', async () => {
    const { wrapper } = await mountView()
    await vi.waitFor(() => expect(wrapper.text()).toContain('Herbe mock'))

    // Non-integer / negative values keep the hint and the button disabled (no POST).
    await wrapper.get('#bot-map-x').setValue('-1')
    expect(wrapper.get('[data-testid="coords-error"]').text()).toContain('whole numbers')
    expect(wrapper.get('[data-testid="launch-button"]').attributes('disabled')).toBeDefined()
    await wrapper.get('#bot-map-x').setValue('1.5')
    expect(wrapper.find('[data-testid="coords-error"]').exists()).toBe(true)

    await fillValidCoords(wrapper)
    expect(wrapper.find('[data-testid="coords-error"]').exists()).toBe(false)
    expect(startMock).not.toHaveBeenCalled()
  })

  it('requires at least one selected resource to launch', async () => {
    const { wrapper } = await mountView()
    await vi.waitFor(() => expect(wrapper.text()).toContain('Herbe mock'))
    await fillValidCoords(wrapper)

    // Valid coords but zero selections: still disabled (spec D2).
    expect(wrapper.get('[data-testid="launch-button"]').attributes('disabled')).toBeDefined()

    await wrapper.get('[data-item="5"]').trigger('click')
    expect(wrapper.get('[data-testid="selection-count"]').text()).toBe('1 selected')
    expect(wrapper.get('[data-testid="launch-button"]').attributes('disabled')).toBeUndefined()
  })

  it('filters the resource list by french or english name', async () => {
    const { wrapper } = await mountView()
    await vi.waitFor(() => expect(wrapper.text()).toContain('Poireau'))

    await wrapper.get('#bot-resource-filter').setValue('poir')
    expect(wrapper.text()).toContain('Poireau')
    expect(wrapper.text()).not.toContain('Herbe mock')

    await wrapper.get('#bot-resource-filter').setValue('herb')
    expect(wrapper.text()).toContain('Herbe mock')
    expect(wrapper.text()).not.toContain('Poireau')

    // No match: empty state, selection untouched.
    await wrapper.get('[data-item="5"]').trigger('click')
    await wrapper.get('#bot-resource-filter').setValue('zzz')
    expect(wrapper.get('[data-testid="resource-list"]').text()).toContain(
      'No resources match the filter.',
    )
    expect(wrapper.get('[data-testid="selection-count"]').text()).toBe('1 selected')
  })

  it('launches with the coordinates and the selected item ids', async () => {
    startMock.mockResolvedValue(runInfo({ state: 'running', map_x: 3, map_y: 7 }))
    const { wrapper } = await mountView()
    await vi.waitFor(() => expect(wrapper.text()).toContain('Herbe mock'))
    await fillValidCoords(wrapper)
    await wrapper.get('[data-item="5"]').trigger('click')
    await wrapper.get('[data-item="6"]').trigger('click')

    await wrapper.get('[data-testid="launch-button"]').trigger('click')

    await vi.waitFor(() => expect(startMock).toHaveBeenCalledWith(3, 7, [5, 6]))
    expect(toastSuccessMock).toHaveBeenCalledWith('Harvest run started', { duration: 3500 })
    await vi.waitFor(() => expect(wrapper.get('[data-testid="run-state"]').text()).toBe('running'))
    expect(wrapper.text()).toContain('Map (3, 7)')
    expect(wrapper.find('[data-testid="stop-button"]').exists()).toBe(true)
  })

  it('toasts the detail and shows the active run when a launch hits 409', async () => {
    // The UI loads an idle run, so Launch is enabled; the server then rejects because a
    // run is already active (RunAlreadyActive), and the refresh surfaces that run.
    runMock
      .mockResolvedValueOnce(runInfo())
      .mockResolvedValue(runInfo({ state: 'running', map_x: 1, map_y: 2 }))
    startMock.mockRejectedValue(new Error('409: {"detail":"a harvest run is already active"}'))
    const { wrapper } = await mountView()
    await vi.waitFor(() => expect(wrapper.text()).toContain('Herbe mock'))
    await fillValidCoords(wrapper)
    await wrapper.get('[data-item="5"]').trigger('click')
    const runsBefore = runMock.mock.calls.length

    await wrapper.get('[data-testid="launch-button"]').trigger('click')

    await vi.waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('a harvest run is already active', {
        duration: 3500,
      }),
    )
    // The failed launch re-fetched the current run so the active one stays visible.
    expect(runMock.mock.calls.length).toBe(runsBefore + 1)
    expect(wrapper.find('[data-testid="stop-button"]').exists()).toBe(true)
  })

  it('stops the active run through the stop button', async () => {
    runMock.mockResolvedValue(runInfo({ state: 'running', map_x: 3, map_y: 7 }))
    stopMock.mockResolvedValue(
      runInfo({
        state: 'stopped',
        map_x: 3,
        map_y: 7,
        result: { available: 10, harvested: 4, rounds: 1 },
      }),
    )
    const { wrapper } = await mountView()
    await vi.waitFor(() => expect(wrapper.find('[data-testid="stop-button"]').exists()).toBe(true))

    await wrapper.get('[data-testid="stop-button"]').trigger('click')

    expect(stopMock).toHaveBeenCalledWith()
    await vi.waitFor(() =>
      expect(toastSuccessMock).toHaveBeenCalledWith('Stop requested', { duration: 3500 }),
    )
    await vi.waitFor(() => expect(wrapper.get('[data-testid="run-state"]').text()).toBe('stopped'))
    // The cooperative stop's outcome renders: result figures, no stop button anymore.
    expect(wrapper.get('[data-testid="run-result"]').text()).toContain(
      'Harvested 4/10 over 1 round',
    )
    expect(wrapper.find('[data-testid="stop-button"]').exists()).toBe(false)
  })

  it('toasts the detail when a stop hits 409 (no active run)', async () => {
    runMock.mockResolvedValue(runInfo({ state: 'running', map_x: 3, map_y: 7 }))
    stopMock.mockRejectedValue(new Error('409: {"detail":"no harvest run is active"}'))
    const { wrapper } = await mountView()
    await vi.waitFor(() => expect(wrapper.find('[data-testid="stop-button"]').exists()).toBe(true))
    const runsBefore = runMock.mock.calls.length

    await wrapper.get('[data-testid="stop-button"]').trigger('click')

    await vi.waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('no harvest run is active', {
        duration: 3500,
      }),
    )
    expect(runMock.mock.calls.length).toBe(runsBefore + 1)
  })

  it('shows the result of a completed run', async () => {
    runMock.mockResolvedValue(
      runInfo({
        state: 'completed',
        map_x: 3,
        map_y: 7,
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

  it('toasts and disables launching when the resource list fails to load', async () => {
    resourcesMock.mockRejectedValue(new Error('500: boom'))
    const { wrapper } = await mountView()

    await vi.waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('500: boom', { duration: 3500 }),
    )
    expect(wrapper.get('[data-testid="resource-list"]').text()).toContain('No resources available.')
    await fillValidCoords(wrapper)
    expect(wrapper.get('[data-testid="launch-button"]').attributes('disabled')).toBeDefined()
  })

  it('stops polling for good when the view unmounts', async () => {
    runMock.mockResolvedValue(runInfo({ state: 'running', map_x: 3, map_y: 7 }))
    const { wrapper, store } = await mountView()
    await vi.waitFor(() => expect(wrapper.get('[data-testid="run-state"]').text()).toBe('running'))
    const setMountedSpy = vi.spyOn(store, 'setViewMounted')

    await wrapper.unmount()

    expect(setMountedSpy).toHaveBeenCalledWith(false)
  })
})
