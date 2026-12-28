<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useRoute, useRouter } from 'vue-router'
import { useReviewStore } from '@/stores/review/review'
import { errMessage, toastError, toastSuccess } from '@/lib/toast'
import ReviewGrid from '@/components/review/ReviewGrid.vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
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
// message never flashes while a fetch is in flight. The store keeps maps as []
// until loaded (not null), so the distinction lives in this view-local flag.
const mapsLoaded = ref(false)
const selectedCellId = ref<number | null>(null)

const selectedCell = computed(() =>
  selectedCellId.value == null
    ? null
    : (cells.value?.find((cell) => cell.cell_id === selectedCellId.value) ?? null),
)
const selectedMap = computed(() => maps.value.find((entry) => entry.map_id === map.value) ?? null)
const selectedResourceName = computed(
  () => resources.value.find((entry) => entry.item_id === resource.value)?.name_fr ?? null,
)
const confirmedCount = computed(() => cells.value?.filter((cell) => cell.verified).length ?? 0)
const canConfirm = computed(
  () => selectedCellId.value != null && resource.value != null && map.value != null,
)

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
  selectedCellId.value = null
  // Old app only fetched grid cells when a resource was selected; a map-only
  // deep link keeps the placeholder instead of drawing a grid nobody can use.
  if (resource.value == null) return
  try {
    await store.loadCells()
  } catch (error) {
    toastError(errMessage(error))
  }
})

function selectCell(cellId: number) {
  selectedCellId.value = cellId
}

// Confirming a cell validates its gfx globally for the selected resource.
async function confirmCell() {
  const cellId = selectedCellId.value
  const itemId = resource.value
  const mapId = map.value
  if (cellId == null || itemId == null || mapId == null) return
  try {
    await store.associate(mapId, cellId, itemId)
    toastSuccess(`cell ${cellId} -> ${selectedResourceName.value ?? itemId}`)
    selectedCellId.value = null
    await store.loadCells()
  } catch (error) {
    toastError(errMessage(error))
  }
}

function clearSelection() {
  selectedCellId.value = null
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
  <div data-view="review" class="space-y-6">
    <section class="flex flex-wrap items-center justify-between gap-6">
      <div class="max-w-2xl space-y-2">
        <p class="flex items-center gap-2 text-xs font-bold tracking-widest text-gold">
          <span class="h-0.5 w-6 bg-gold" />
          GFX ASSOCIATION
        </p>
        <h2 class="text-3xl font-bold">Confirm every cell with confidence</h2>
        <p class="text-sm text-muted-foreground">
          Select a resource, open its map, and confirm the artwork pair.
        </p>
      </div>
      <Button variant="outline" size="lg" @click="router.push('/viewer')">Open in viewer</Button>
    </section>

    <div class="grid gap-6 xl:grid-cols-[300px_minmax(0,1fr)]">
      <Card class="xl:h-[650px]">
        <CardHeader>
          <CardTitle>Review setup</CardTitle>
          <CardDescription>Choose the pair to validate</CardDescription>
        </CardHeader>
        <CardContent class="flex flex-col gap-4">
          <div class="space-y-1.5">
            <label class="text-sm font-medium" for="review-resource">Resource</label>
            <Select v-model="resourceModel">
              <SelectTrigger id="review-resource" class="w-full">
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
          </div>

          <div class="space-y-1.5">
            <label class="text-sm font-medium" for="review-region">Region</label>
            <Select v-model="regionModel">
              <SelectTrigger id="review-region" class="w-full">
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

          <div class="space-y-1.5">
            <label class="text-sm font-medium" for="review-map">Map</label>
            <p v-if="resource == null" class="text-sm text-muted-foreground">
              Choose a resource to list its maps.
            </p>
            <template v-else>
              <Select v-if="maps.length" v-model="mapModel">
                <SelectTrigger id="review-map" class="w-full">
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

          <div class="space-y-2 rounded-xl bg-muted p-3">
            <p class="text-sm font-medium">How review works</p>
            <p class="text-xs text-muted-foreground">
              Click a cell to select it, then confirm that its GFX equals the selected resource,
              globally.
            </p>
          </div>

          <div class="mt-auto flex items-center justify-between gap-2">
            <span class="text-xs text-muted-foreground">Progress</span>
            <Badge variant="secondary">{{ confirmedCount }} confirmed</Badge>
          </div>
        </CardContent>
      </Card>

      <Card class="xl:h-[650px]">
        <CardHeader>
          <div class="flex items-start justify-between gap-4">
            <div class="space-y-1.5">
              <CardTitle v-if="map != null">Map {{ map }}</CardTitle>
              <CardTitle v-else>Map review</CardTitle>
              <CardDescription v-if="selectedMap != null">
                Position {{ selectedMap.pos_x }}, {{ selectedMap.pos_y }}
              </CardDescription>
              <CardDescription v-else>Choose a map to draw the grid.</CardDescription>
            </div>
            <Badge variant="secondary">{{ confirmedCount }} confirmed</Badge>
          </div>
        </CardHeader>
        <CardContent class="flex min-h-0 flex-1 flex-col gap-4">
          <div class="grid min-h-0 flex-1 gap-4 lg:grid-cols-[minmax(0,1fr)_220px]">
            <div class="flex min-h-0 flex-col gap-3">
              <ReviewGrid
                v-if="map != null && cells != null"
                :cells="cells"
                :selected-resource="resource"
                :selected-cell="selectedCellId"
                class="min-h-0 flex-1"
                @cell-click="selectCell"
              />
              <p v-else class="text-sm text-muted-foreground">Choose a map to draw the grid.</p>
              <div class="flex flex-wrap gap-4 text-xs text-muted-foreground">
                <span class="flex items-center gap-1.5">
                  <span class="size-2.5 rounded-full bg-[#2e7d32]" /> Confirmed
                </span>
                <span class="flex items-center gap-1.5">
                  <span class="size-2.5 rounded-full bg-[#c9a227]" /> Probable
                </span>
                <span class="flex items-center gap-1.5">
                  <span class="size-2.5 rounded-full bg-[#33506b]" /> Farm cell
                </span>
              </div>
            </div>

            <div class="flex flex-col gap-3 rounded-xl bg-muted p-4">
              <div class="space-y-1">
                <p class="font-semibold">Selected cell</p>
                <p class="text-xs text-muted-foreground">
                  {{ selectedCellId == null ? 'No cell selected' : `Cell ${selectedCellId}` }}
                </p>
              </div>
              <dl class="space-y-2 text-xs">
                <div class="flex justify-between gap-2">
                  <dt class="text-muted-foreground">Map</dt>
                  <dd>{{ map ?? '—' }}</dd>
                </div>
                <div class="flex justify-between gap-2">
                  <dt class="text-muted-foreground">Position</dt>
                  <dd>
                    {{ selectedMap != null ? `${selectedMap.pos_x}, ${selectedMap.pos_y}` : '—' }}
                  </dd>
                </div>
                <div class="flex justify-between gap-2">
                  <dt class="text-muted-foreground">Resource</dt>
                  <dd>{{ selectedResourceName ?? '—' }}</dd>
                </div>
                <div class="flex justify-between gap-2">
                  <dt class="text-muted-foreground">GFX</dt>
                  <dd>{{ selectedCell?.gfx_ids[0] ?? '—' }}</dd>
                </div>
              </dl>
              <p class="text-xs text-muted-foreground">
                {{ selectedCell?.verified ? 'Confirmed pair' : 'Probable match' }}
              </p>
              <div class="mt-auto space-y-2">
                <Button
                  class="w-full"
                  :disabled="!canConfirm"
                  data-testid="confirm-cell"
                  @click="confirmCell"
                >
                  Confirm cell
                </Button>
                <Button
                  variant="outline"
                  class="w-full"
                  :disabled="selectedCellId == null"
                  data-testid="clear-selection"
                  @click="clearSelection"
                >
                  Clear selection
                </Button>
              </div>
            </div>
          </div>

          <p class="text-xs text-muted-foreground">
            Green = confirmed · yellow = probable · blue = farm cell.
          </p>
        </CardContent>
      </Card>
    </div>
  </div>
</template>
