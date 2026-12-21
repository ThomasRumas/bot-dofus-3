import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import {
  getHarvest,
  getViewerResources,
  getWorlds,
  type HarvestPosition,
  type ViewerResource,
  type WorldView,
} from '@/services/studio/studio'

export const useViewerStore = defineStore('viewer', () => {
  const worlds = ref<WorldView[]>([])
  const resources = ref<ViewerResource[]>([])
  const world = ref<number | null>(null)
  const selected = ref<ViewerResource[]>([])
  /** Harvest positions per world — mirrors the old app's in-memory harvestCache. */
  const harvestCache = ref<Record<number, HarvestPosition[]>>({})

  const currentWorld = computed(() => worlds.value.find((w) => w.id === world.value) ?? null)

  /** Load worlds + resources; keep the previous world when it still exists, else default to the first. */
  async function load() {
    worlds.value = await getWorlds()
    resources.value = await getViewerResources()
    if (!worlds.value.some((w) => w.id === world.value)) world.value = worlds.value[0]?.id ?? null
  }

  function setWorld(id: number) {
    world.value = id
  }

  /** Old checkbox handler: add when checked (no duplicates), remove by item id when unchecked. */
  function toggleResource(resource: ViewerResource, checked: boolean) {
    if (checked) {
      if (!selected.value.some((x) => x.item_id === resource.item_id)) selected.value.push(resource)
    } else {
      selected.value = selected.value.filter((x) => x.item_id !== resource.item_id)
    }
  }

  /** Cached per world; failures are not cached (old harvestFor only stored successful responses). */
  async function harvestFor(worldId: number): Promise<HarvestPosition[]> {
    const cached = harvestCache.value[worldId]
    if (cached) return cached
    const positions = await getHarvest(worldId)
    harvestCache.value[worldId] = positions
    return positions
  }

  return {
    worlds,
    resources,
    world,
    selected,
    harvestCache,
    currentWorld,
    load,
    setWorld,
    toggleResource,
    harvestFor,
  }
})
