<script setup lang="ts">
import L from 'leaflet'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getMapAt, type WorldView } from '@/services/studio/studio'
import { useViewerStore } from '@/stores/viewer/viewer'
import { errMessage, toastError } from '@/lib/toast'
import { cellLatLng } from './tile-map.utils'

const TILE_BASE = 'https://dofus-maps.com/tiles'

const props = defineProps<{ world: WorldView }>()
const store = useViewerStore()
const container = ref<HTMLElement | null>(null)

let map: L.Map | null = null
let markerLayer: L.LayerGroup | null = null

function initMap() {
  if (map) map.remove()
  const world = props.world
  // width/height are nullable in the API; JS coerced null to 0 in the old app, so do the same.
  map = L.map(container.value as HTMLElement, {
    crs: L.CRS.Simple,
    zoomControl: true,
    minZoom: 0,
    maxZoom: world.maxZoom + 1,
  })
  const bounds = L.latLngBounds(
    map.unproject([0, world.height ?? 0], world.maxZoom),
    map.unproject([world.width ?? 0, 0], world.maxZoom),
  )
  L.tileLayer(`${TILE_BASE}/${world.id}/{z}/{x}_{y}.webp`, {
    tileSize: world.tileSize,
    bounds,
    maxNativeZoom: world.maxZoom,
    noWrap: true,
  }).addTo(map)
  map.fitBounds(bounds)
  map.invalidateSize()
  markerLayer = L.layerGroup().addTo(map)
}

async function drawMarkers() {
  const activeMap = map
  const layer = markerLayer
  if (!activeMap || !layer) return
  layer.clearLayers()
  const selected = store.selected
  if (!selected.length) return
  const world = props.world
  let positions
  try {
    positions = await store.harvestFor(world.id)
  } catch (error) {
    toastError(errMessage(error))
    return
  }
  const byItem = new Map(selected.map((s) => [s.item_id, s]))
  for (const position of positions) {
    const resource = byItem.get(position.itemId)
    // Skip stale draws when the world/map was switched while the harvest fetch was in flight.
    if (!resource || layer !== markerLayer || activeMap !== map) continue
    const marker = L.marker(
      cellLatLng(world, position.x, position.y, (point, zoom) => activeMap.unproject(point, zoom)),
      {
        icon: L.icon({
          iconUrl: `/maps/icons/items/${resource.icon}.png`,
          iconSize: [26, 26],
          iconAnchor: [13, 13],
        }),
      },
    )
    marker.bindTooltip(`${resource.name} ×${position.count} — click to review this map (new tab)`, {
      direction: 'top',
    })
    marker.on('click', async () => {
      try {
        const res = await getMapAt(world.id, position.x, position.y)
        window.open(`/review?resource=${position.itemId}&map=${res.map_id}`, '_blank')
      } catch (error) {
        toastError(`no map at this spot: ${errMessage(error)}`)
      }
    })
    layer.addLayer(marker)
  }
}

async function redraw() {
  initMap()
  await drawMarkers()
}

onMounted(redraw)
watch(() => props.world.id, redraw)
// Old checkbox handlers redrew markers on every selection change; toggleResource
// pushes in place, so watch deeply.
watch(
  () => store.selected,
  () => {
    void drawMarkers()
  },
  { deep: true },
)
onBeforeUnmount(() => {
  map?.remove()
  map = null
  markerLayer = null
})
</script>

<template>
  <div ref="container" class="tilemap h-full w-full" data-slot="tilemap" />
</template>
