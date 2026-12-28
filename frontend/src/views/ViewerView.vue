<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useViewerStore } from '@/stores/viewer/viewer'
import { errMessage, toastError } from '@/lib/toast'
import ResourcePicker from '@/components/viewer/ResourcePicker.vue'
import TileMapView from '@/components/viewer/TileMapView.vue'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

const store = useViewerStore()
const { worlds, resources, selected, currentWorld } = storeToRefs(store)
// shortcut: "loaded vs empty" lives in this view-local flag because the store's
// worlds/resources are [] until loaded (not null); move it into the store if another
// view needs the distinction.
const loaded = ref(false)
const resourceFilter = ref('')

const selectedIds = computed(() => selected.value.map((resource) => resource.item_id))
const filteredResources = computed(() => {
  const needle = resourceFilter.value.trim().toLowerCase()
  if (!needle) return resources.value
  return resources.value.filter((resource) => resource.name.toLowerCase().includes(needle))
})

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
  <div data-view="viewer" class="space-y-6">
    <section class="flex flex-wrap items-center justify-between gap-6">
      <div class="max-w-2xl space-y-2">
        <p class="flex items-center gap-2 text-xs font-bold tracking-widest text-gold">
          <span class="h-0.5 w-6 bg-gold" />
          WORLD OVERVIEW
        </p>
        <h2 class="text-3xl font-bold">Every harvest position, in view</h2>
        <p class="text-sm text-muted-foreground">
          Select resources to reveal their discovered map locations.
        </p>
      </div>
      <Select v-model="worldModel" class="w-[220px]">
        <SelectTrigger class="w-full">
          <SelectValue placeholder="World" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem v-for="world in worlds" :key="world.id" :value="String(world.id)">
            {{ world.name }}
          </SelectItem>
        </SelectContent>
      </Select>
    </section>

    <template v-if="loaded && worlds.length && currentWorld">
      <div class="grid gap-6 xl:grid-cols-[300px_minmax(0,1fr)]">
        <Card class="xl:h-[650px]">
          <CardHeader>
            <CardTitle>
              Harvest resources
              <span class="font-normal text-muted-foreground">({{ resources.length }})</span>
            </CardTitle>
            <CardDescription
              >{{ selected.length }} of {{ resources.length }} selected</CardDescription
            >
          </CardHeader>
          <CardContent class="flex min-h-0 flex-1 flex-col gap-3">
            <Input v-model="resourceFilter" placeholder="Filter resources…" />
            <div class="min-h-0 flex-1 overflow-y-auto">
              <ResourcePicker
                :resources="filteredResources"
                :selected-ids="selectedIds"
                @toggle="(resource, checked) => store.toggleResource(resource, checked)"
              />
            </div>
            <div class="flex items-center justify-between gap-2">
              <span class="text-xs text-muted-foreground">Markers update instantly</span>
              <Badge variant="secondary">{{ selected.length }} selected</Badge>
            </div>
          </CardContent>
        </Card>

        <Card class="xl:h-[650px]">
          <CardHeader>
            <div class="flex items-start justify-between gap-4">
              <div class="space-y-1.5">
                <CardTitle>{{ currentWorld.name }}</CardTitle>
                <CardDescription>Harvest positions for selected resources</CardDescription>
              </div>
              <Badge variant="secondary">{{ selected.length }} resources</Badge>
            </div>
          </CardHeader>
          <CardContent class="flex min-h-0 flex-1 flex-col gap-3">
            <div class="min-h-[420px] flex-1 overflow-hidden rounded-xl border bg-background">
              <TileMapView :world="currentWorld" class="h-full w-full" />
            </div>
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs text-muted-foreground"> Click a marker to review this map </span>
              <span class="text-xs text-mint">Selected resources are drawn on the world map</span>
            </div>
          </CardContent>
        </Card>
      </div>
    </template>
    <p v-else-if="loaded" class="text-sm text-muted-foreground">
      No world metadata (run the fetch script).
    </p>
  </div>
</template>
