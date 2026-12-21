<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useRoute, useRouter } from 'vue-router'
import { useReviewStore } from '@/stores/review/review'
import { errMessage, toastError, toastSuccess } from '@/lib/toast'
import ReviewGrid from '@/components/review/ReviewGrid.vue'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

const store = useReviewStore()
const route = useRoute()
const router = useRouter()
const { resources, regions, maps, cells, resource, region, map } = storeToRefs(store)

// reka-ui Select model values are strings; the store keeps numeric ids.
const resourceModel = computed({
  get: () => (resource.value != null ? String(resource.value) : ''),
  set: (value: string) => {
    if (value) store.selectResource(Number(value))
  },
})
const regionModel = computed({
  // "All regions" uses an "all" sentinel: reka-ui renders the placeholder for empty values.
  get: () => (region.value != null ? String(region.value) : 'all'),
  set: (value: string) => store.selectRegion(value === 'all' ? null : Number(value)),
})
const mapModel = computed({
  get: () => (map.value != null ? String(map.value) : ''),
  set: (value: string) => {
    if (value) store.selectMap(Number(value))
  },
})

// Distinguish "maps still loading" from "resource has no maps" so the empty
// message never flashes while a fetch is in flight.
const mapsLoaded = ref(false)

watch([resource, region], async () => {
  mapsLoaded.value = false
  try {
    await store.loadMaps()
  } catch (error) {
    toastError(errMessage(error))
  } finally {
    mapsLoaded.value = true
  }
})

watch(map, async () => {
  // Old app only fetched grid cells when a resource was selected; a map-only
  // deep link keeps the placeholder instead of drawing a grid nobody can use.
  if (resource.value == null) return
  try {
    await store.loadCells()
  } catch (error) {
    toastError(errMessage(error))
  }
})

// Old grid click handler: needs both selections; confirm the cell, toast, reload the grid.
async function onCellClick(cellId: number) {
  const itemId = resource.value
  const mapId = map.value
  if (itemId == null || mapId == null) return
  try {
    await store.associate(mapId, cellId, itemId)
    const selected = resources.value.find((entry) => entry.item_id === itemId)
    toastSuccess(`cell ${cellId} -> ${selected ? selected.name_fr : itemId}`)
    await store.loadCells()
  } catch (error) {
    toastError(errMessage(error))
  }
}

onMounted(async () => {
  // Deep link from a viewer marker: pre-select, then strip the query so later
  // dropdown changes don't re-apply the same values (old history.replaceState).
  const query = route.query
  if (query.resource != null || query.map != null) {
    store.applyQuery(query)
    void router.replace({ path: '/review' })
  }
  try {
    await store.loadOptions()
  } catch (error) {
    toastError(errMessage(error))
  }
})
</script>

<template>
  <div data-view="review" class="space-y-4">
    <h1 class="text-lg font-semibold">Harvest review</h1>
    <div class="grid gap-3.5 lg:grid-cols-[320px_1fr]">
      <Card>
        <CardHeader>
          <CardTitle>
            Resources
            <span class="font-normal text-muted-foreground">({{ resources.length }})</span>
          </CardTitle>
        </CardHeader>
        <CardContent>
          <Select v-model="resourceModel">
            <SelectTrigger class="w-full">
              <SelectValue placeholder="Resource" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem
                v-for="item in resources"
                :key="item.item_id"
                :value="String(item.item_id)"
              >
                {{ item.name_fr }} ({{ item.item_id }})
              </SelectItem>
            </SelectContent>
          </Select>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Map</CardTitle>
        </CardHeader>
        <CardContent class="space-y-2.5">
          <div>
            <label class="text-sm text-muted-foreground">Region</label>
            <Select v-model="regionModel">
              <SelectTrigger class="mt-1 w-full">
                <SelectValue placeholder="All regions" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All regions</SelectItem>
                <SelectItem
                  v-for="group in regions"
                  :key="group.area_id"
                  :value="String(group.area_id)"
                >
                  {{ group.name }}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div>
            <p v-if="resource == null" class="text-sm text-muted-foreground">
              Choose a resource to list its maps.
            </p>
            <template v-else>
              <Select v-if="maps.length" v-model="mapModel">
                <SelectTrigger class="w-full">
                  <SelectValue placeholder="Map" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem
                    v-for="entry in maps"
                    :key="entry.map_id"
                    :value="String(entry.map_id)"
                  >
                    [{{ entry.world_map }}] ({{ entry.pos_x }},{{ entry.pos_y }}) ·
                    {{ entry.sub_area ?? '' }} · {{ entry.region ?? '' }}
                  </SelectItem>
                </SelectContent>
              </Select>
              <p v-else-if="mapsLoaded" class="text-sm text-muted-foreground">
                No maps for this resource{{ region != null ? ' in this region' : '' }}.
              </p>
            </template>
          </div>
          <div>
            <ReviewGrid
              v-if="map != null && cells != null"
              :cells="cells"
              :selected-resource="resource"
              @cell-click="onCellClick"
            />
            <p v-else class="text-sm text-muted-foreground">Choose a map to draw the grid.</p>
          </div>
          <p class="text-sm text-muted-foreground">
            Green = confirmed gfx · yellow = probable · blue = farm cell. Clicking a cell confirms
            its gfx = the selected resource, globally.
          </p>
        </CardContent>
      </Card>
    </div>
  </div>
</template>
