/**
 * Typed endpoint calls for the FastAPI studio API.
 * DTOs mirror the backend boundary schemas (`presentation/http/schemas.py`).
 */
import { apiGet } from '../api/api'

export type GfxPair = {
  gfx_id: number
  status: string
  confidence: number
}

export type DashboardRow = {
  item_id: number
  name_fr: string
  name_en: string
  level: number | null
  job: string | null
  icon: number | null
  total: number | null
  pairs: GfxPair[]
}

export type WorldView = {
  id: number
  name: string
  originX: number
  originY: number
  cellW: number
  cellH: number
  width: number | null
  height: number | null
  maxZoom: number
  tileSize: number
}

export type HarvestPosition = {
  x: number
  y: number
  itemId: number
  count: number
}

export type MapAt = {
  map_id: number
  world_map: number
  pos_x: number
  pos_y: number
}

export type ViewerResource = {
  item_id: number
  name: string
  level: number | null
  job: string | null
  icon: number | null
}

export type ReviewResource = {
  item_id: number
  name_fr: string
  name_en: string
  level: number | null
  job: string | null
  icon: number | null
  total: number | null
}

export type HarvestRunState = 'idle' | 'running' | 'stopping' | 'stopped' | 'completed' | 'error'

export type HarvestRunResult = {
  available: number
  harvested: number
  rounds: number
}

export type HarvestRunInfo = {
  state: HarvestRunState
  map_x: number | null
  map_y: number | null
  result: HarvestRunResult | null
  error: string | null
}

export type Region = {
  area_id: number
  name: string
}

export type ResourceMap = {
  map_id: number
  world_map: number
  pos_x: number
  pos_y: number
  sub_area: string | null
  region: string | null
  area_id: number | null
}

export type CellView = {
  cell_id: number
  gfx_ids: number[]
  item_id: number | null
  verified: boolean
  farm: boolean
}

export type MapCells = {
  cells: CellView[]
  farm_cells: number[]
}

export type MappingRow = {
  item_id: number | null
  status: string
  confidence: number
  source: string
}

export type AssociateResult = {
  old: MappingRow | null
  new: MappingRow | null
  superseded: number[]
}

export function getDashboard(): Promise<DashboardRow[]> {
  return apiGet<DashboardRow[]>('/api/dashboard')
}

export function getWorlds(): Promise<WorldView[]> {
  return apiGet<WorldView[]>('/api/viewer/worlds')
}

export function getViewerResources(): Promise<ViewerResource[]> {
  return apiGet<ViewerResource[]>('/api/viewer/resources')
}

export function getHarvest(world: number): Promise<HarvestPosition[]> {
  return apiGet<HarvestPosition[]>(`/api/viewer/harvest/${world}`)
}

export function getMapAt(world: number, x: number, y: number): Promise<MapAt> {
  const query = new URLSearchParams({ world: String(world), x: String(x), y: String(y) })
  return apiGet<MapAt>(`/api/viewer/map-at?${query}`)
}

export function getReviewResources(): Promise<ReviewResource[]> {
  return apiGet<ReviewResource[]>('/api/review/resources')
}

export function getReviewRegions(): Promise<Region[]> {
  return apiGet<Region[]>('/api/review/regions')
}

export function getResourceMaps(itemId: number, region?: number): Promise<ResourceMap[]> {
  const query = region != null ? `?region=${region}` : ''
  return apiGet<ResourceMap[]>(`/api/review/resources/${itemId}/maps${query}`)
}

export function getMapCells(mapId: number): Promise<MapCells> {
  return apiGet<MapCells>(`/api/review/maps/${mapId}/cells`)
}

export function getBotRun(): Promise<HarvestRunInfo> {
  return apiGet<HarvestRunInfo>('/api/bot/runs/current')
}

export function startBotRun(
  mapX: number,
  mapY: number,
  itemIds: number[],
): Promise<HarvestRunInfo> {
  return apiGet<HarvestRunInfo>('/api/bot/runs', {
    method: 'POST',
    body: JSON.stringify({ map_x: mapX, map_y: mapY, item_ids: itemIds }),
  })
}

export function stopBotRun(): Promise<HarvestRunInfo> {
  return apiGet<HarvestRunInfo>('/api/bot/runs/stop', { method: 'POST' })
}

export function associateCell(
  mapId: number,
  cellId: number,
  itemId: number,
): Promise<AssociateResult> {
  return apiGet<AssociateResult>(`/api/review/maps/${mapId}/cells/${cellId}/associate`, {
    method: 'POST',
    body: JSON.stringify({ item_id: itemId }),
  })
}
