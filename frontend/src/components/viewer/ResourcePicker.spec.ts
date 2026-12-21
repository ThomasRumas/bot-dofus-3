import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import type { ViewerResource } from '@/services/studio/studio'
import ResourcePicker from './ResourcePicker.vue'

function resource(itemId: number, name: string, job: string): ViewerResource {
  return { item_id: itemId, name, level: itemId, job, icon: itemId }
}

const resources = [
  resource(11, 'Herbe', 'Gatherer'),
  resource(12, 'Poireau', 'Gatherer'),
  resource(21, 'Farine', 'Baker'),
]

function mountPicker(selectedIds: number[] = []) {
  return mount(ResourcePicker, { props: { resources, selectedIds } })
}

describe('ResourcePicker', () => {
  it('groups resources by job with sorted sections and counts', () => {
    const wrapper = mountPicker()
    const triggers = wrapper.findAll('[data-slot="collapsible-trigger"]')

    expect(triggers).toHaveLength(2)
    expect(triggers[0]?.text()).toContain('Baker')
    expect(triggers[0]?.text()).toContain('1 resources')
    expect(triggers[1]?.text()).toContain('Gatherer')
    expect(triggers[1]?.text()).toContain('2 resources')
  })

  it('opens the sections that hold a selection and keeps the others closed', () => {
    const open = mountPicker([21])
    // Baker is selected -> its content (and the resource row) is rendered; Gatherer's is not.
    expect(open.text()).toContain('Farine')
    expect(open.find('img[alt=""]').exists()).toBe(true)
    expect(open.text()).not.toContain('Herbe')

    const closed = mountPicker()
    expect(closed.text()).not.toContain('Farine')
    expect(closed.text()).not.toContain('Herbe')
  })

  it('emits toggle with the resource and checked state on checkbox click', async () => {
    const wrapper = mountPicker()
    const trigger = wrapper.findAll('[data-slot="collapsible-trigger"]')[1]
    // Open the Gatherer section first so its checkbox is mounted.
    await trigger?.trigger('click')

    const checkboxButton = wrapper.get('[role="checkbox"]')
    await checkboxButton.trigger('click')

    expect(wrapper.emitted('toggle')?.[0]).toEqual([resources[0], true])
  })

  it('hides the icon when the image fails to load', async () => {
    const wrapper = mountPicker([11])
    const image = wrapper.get('img')

    await image.trigger('error')

    expect((image.element as HTMLImageElement).style.display).toBe('none')
  })
})
