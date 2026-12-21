<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useViewerStore } from '@/stores/viewer/viewer'
import { errMessage, toastError } from '@/lib/toast'
import ResourcePicker from '@/components/viewer/ResourcePicker.vue'
import TileMapView from '@/components/viewer/TileMapView.vue'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

const store = useViewerStore()
const { worlds, resources, selected, currentWorld } = storeToRefs(store)
const loaded = ref(false)

const selectedIds = computed(() => selected.value.map((resource) => resource.item_id))

// reka-ui Select model values are strings; the store keeps numeric world ids.
const worldModel = computed({
  get: () => (store.world != null ? String(store.world) : ''),
  set: (value: string) => {
    if (value) store.setWorld(Number(value))
  },
})

onMounted(async () => {
  try {
    await store.load()
  } catch (error) {
    toastError(errMessage(error))
  } finally {
    loaded.value = true
  }
})
</script>

<template>
  <div data-view="viewer" class="relative flex h-full min-h-0 w-full">
    <template v-if="loaded && worlds.length && currentWorld">
      <aside class="flex w-80 shrink-0 flex-col overflow-y-auto border-r border-border bg-card p-3">
        <div class="mb-2 text-sm font-semibold">
          Harvest resources
          <span class="font-normal text-muted-foreground">({{ resources.length }})</span>
        </div>
        <ResourcePicker
          :resources="resources"
          :selected-ids="selectedIds"
          @toggle="(resource, checked) => store.toggleResource(resource, checked)"
        />
      </aside>
      <TileMapView :world="currentWorld" class="min-w-0 flex-1" />
      <div class="absolute right-3 top-3 z-[1000] rounded-lg border border-border bg-card p-1.5">
        <Select v-model="worldModel">
          <SelectTrigger class="w-[200px]">
            <SelectValue placeholder="World" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem v-for="world in worlds" :key="world.id" :value="String(world.id)">
              {{ world.name }}
            </SelectItem>
          </SelectContent>
        </Select>
      </div>
    </template>
    <p v-else-if="loaded" class="p-4 text-sm text-muted-foreground">
      No world metadata (run the fetch script).
    </p>
  </div>
</template>
