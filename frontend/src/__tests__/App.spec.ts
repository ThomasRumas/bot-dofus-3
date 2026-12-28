import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import App from '../App.vue'
import router from '../router'

// The real vue-sonner Toaster needs browser APIs jsdom lacks; the shell only hosts it,
// so render a marker in its place (same mocking pattern as the reference project).
// The views toast through `toast`, so stub it alongside.
vi.mock('vue-sonner', async () => {
  const { defineComponent, h } = await import('vue')
  type ToastFn = (message: string, options?: { duration?: number }) => void
  const toastFn = () => vi.fn<ToastFn>()
  return {
    Toaster: defineComponent({
      name: 'MockToaster',
      render: () => h('div', { 'data-mock-toaster': '' }),
    }),
    toast: { success: toastFn(), error: toastFn(), info: toastFn(), warning: toastFn() },
  }
})

// The migrated views fetch on mount; the shell tests run against an empty backend.
vi.mock('@/services/studio/studio', () => ({
  getDashboard: vi.fn<() => Promise<unknown[]>>(async () => []),
  getWorlds: vi.fn<() => Promise<unknown[]>>(async () => []),
  getViewerResources: vi.fn<() => Promise<unknown[]>>(async () => []),
  getJobs: vi.fn<() => Promise<unknown[]>>(async () => []),
  getHarvest: vi.fn<() => Promise<unknown[]>>(async () => []),
  getMapAt: vi.fn<() => Promise<Record<string, number>>>(async () => ({
    map_id: 1,
    world_map: 1,
    pos_x: 0,
    pos_y: 0,
  })),
  getReviewResources: vi.fn<() => Promise<unknown[]>>(async () => []),
  getReviewRegions: vi.fn<() => Promise<unknown[]>>(async () => []),
  getResourceMaps: vi.fn<() => Promise<unknown[]>>(async () => []),
  getMapCells: vi.fn<() => Promise<Record<string, unknown>>>(async () => ({
    cells: [],
    farm_cells: [],
  })),
  associateCell: vi.fn<() => Promise<Record<string, unknown>>>(async () => ({
    old: null,
    new: null,
    superseded: [],
  })),
  getBotRun: vi.fn<() => Promise<Record<string, unknown>>>(async () => ({
    state: 'idle',
    map_x: null,
    map_y: null,
    result: null,
    error: null,
    map_id: null,
    map_index: null,
    map_count: null,
  })),
  stopBotRun: vi.fn<() => Promise<Record<string, unknown>>>(async () => ({})),
  generatePath: vi.fn<() => Promise<Record<string, unknown>>>(async () => ({
    maps: [],
    step_count: 0,
    map_count: 0,
    resource_count: 0,
  })),
  startPathBotRun: vi.fn<() => Promise<Record<string, unknown>>>(async () => ({})),
}))

enableAutoUnmount(afterEach)

function mountShell() {
  return mount(App, { global: { plugins: [createPinia(), router] } })
}

describe('App shell', () => {
  beforeEach(async () => {
    await router.push('/')
    await router.isReady()
  })

  it('renders the studio sidebar with navigation for the four views, harvest first', () => {
    const wrapper = mountShell()
    expect(wrapper.text()).toContain('Dofus Studio')
    expect(wrapper.text()).toContain('GFX MAPPING')
    const nav = wrapper.get('nav[aria-label="Studio views"]')
    expect(nav.text()).toContain('Harvest')
    expect(nav.text()).toContain('Dashboard')
    expect(nav.text()).toContain('Map explorer')
    expect(nav.text()).toContain('Review mappings')
    const links = nav.findAll('a')
    expect(links[0]?.text()).toContain('Harvest')
    expect(links[0]?.attributes('href')).toBe('/')
    expect(links[1]?.attributes('href')).toBe('/viewer')
  })

  it('hosts the app-level toaster', () => {
    const wrapper = mountShell()
    expect(wrapper.find('[data-mock-toaster]').exists()).toBe(true)
  })

  it('shows the current route title from the router meta in the shell header', async () => {
    const wrapper = mountShell()
    expect(wrapper.get('h1').text()).toBe('Harvest workspace')

    await router.push('/dashboard')
    await vi.waitFor(() => expect(wrapper.get('h1').text()).toBe('Dashboard'))
  })

  it('shows the bot-launch page at the root route', async () => {
    const wrapper = mountShell()
    await vi.waitFor(() => expect(wrapper.find('[data-view="bot"]').exists()).toBe(true))
    expect(wrapper.get('[data-view="bot"]').text()).toContain('Build a harvest route')
    expect(wrapper.find('[data-view="dashboard"]').exists()).toBe(false)
    expect(wrapper.find('[data-view="viewer"]').exists()).toBe(false)
    expect(wrapper.find('[data-view="review"]').exists()).toBe(false)
  })

  it('shows the dashboard at /dashboard', async () => {
    await router.push('/dashboard')
    const wrapper = mountShell()
    expect(wrapper.get('[data-view="dashboard"]').text()).toContain('Resources & confidence')
    expect(wrapper.find('[data-view="bot"]').exists()).toBe(false)
  })

  it('navigates to the map viewer in the full-bleed layout', async () => {
    const wrapper = mountShell()
    await wrapper.get('a[href="/viewer"]').trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('viewer'))
    await vi.waitFor(() =>
      expect(wrapper.get('[data-view="viewer"]').text()).toContain(
        'No world metadata (run the fetch script).',
      ),
    )
    expect(wrapper.find('[data-view="dashboard"]').exists()).toBe(false)
    // The approved shell keeps every route inside the scrolling workspace column.
    const main = wrapper.get('main')
    expect(main.classes()).toContain('overflow-y-auto')
    expect(main.classes()).not.toContain('max-w-5xl')
  })

  it('navigates to the review view', async () => {
    const wrapper = mountShell()
    await wrapper.get('a[href="/review"]').trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('review'))
    expect(wrapper.get('[data-view="review"]').text()).toContain(
      'Confirm every cell with confidence',
    )
    expect(wrapper.get('[data-view="review"]').text()).toContain(
      'Choose a resource to list its maps.',
    )
  })

  it('redirects unknown routes to the bot-launch page', async () => {
    await router.push('/nope')
    await router.isReady()
    expect(router.currentRoute.value.name).toBe('bot')
    const wrapper = mountShell()
    await vi.waitFor(() => expect(wrapper.find('[data-view="bot"]').exists()).toBe(true))
    expect(wrapper.find('[data-view="dashboard"]').exists()).toBe(false)
  })
})
