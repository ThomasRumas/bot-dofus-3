import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import App from '../App.vue'
import router from '../router'

// The real vue-sonner Toaster needs browser APIs jsdom lacks; the shell only hosts it,
// so render a marker in its place (same mocking pattern as the reference project).
vi.mock('vue-sonner', async () => {
  const { defineComponent, h } = await import('vue')
  return {
    Toaster: defineComponent({
      name: 'MockToaster',
      render: () => h('div', { 'data-mock-toaster': '' }),
    }),
  }
})

enableAutoUnmount(afterEach)

function mountShell() {
  return mount(App, { global: { plugins: [createPinia(), router] } })
}

describe('App shell', () => {
  beforeEach(async () => {
    await router.push('/')
    await router.isReady()
  })

  it('renders the studio header with navigation for the three views', () => {
    const wrapper = mountShell()
    expect(wrapper.text()).toContain('Dofus GFX Mapping Studio')
    const nav = wrapper.get('nav[aria-label="Studio views"]')
    expect(nav.text()).toContain('Dashboard')
    expect(nav.text()).toContain('Map viewer')
    expect(nav.text()).toContain('Review')
  })

  it('hosts the app-level toaster', () => {
    const wrapper = mountShell()
    expect(wrapper.find('[data-mock-toaster]').exists()).toBe(true)
  })

  it('shows the dashboard placeholder at the root route', () => {
    const wrapper = mountShell()
    expect(wrapper.get('[data-view="dashboard"]').text()).toContain('Placeholder')
    expect(wrapper.find('[data-view="viewer"]').exists()).toBe(false)
    expect(wrapper.find('[data-view="review"]').exists()).toBe(false)
  })

  it('navigates to the map viewer placeholder', async () => {
    const wrapper = mountShell()
    await wrapper.get('a[href="/viewer"]').trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('viewer'))
    expect(wrapper.get('[data-view="viewer"]').text()).toContain('Map viewer')
    expect(wrapper.find('[data-view="dashboard"]').exists()).toBe(false)
  })

  it('navigates to the review placeholder', async () => {
    const wrapper = mountShell()
    await wrapper.get('a[href="/review"]').trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('review'))
    expect(wrapper.get('[data-view="review"]').text()).toContain('Placeholder')
  })

  it('redirects unknown routes to the dashboard', async () => {
    await router.push('/nope')
    await router.isReady()
    expect(router.currentRoute.value.name).toBe('dashboard')
    const wrapper = mountShell()
    expect(wrapper.find('[data-view="dashboard"]').exists()).toBe(true)
  })
})
