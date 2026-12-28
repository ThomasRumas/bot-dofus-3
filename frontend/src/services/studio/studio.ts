/**
 * Typed endpoint calls for the FastAPI studio API.
 * DTOs mirror the backend boundary schemas (`presentation/http/schemas.py`).
 */
import { apiRequest } from '../api/api'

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
  /** Path-run progress (feature 016); null in single-map mode. map_index is 1-based. */
  map_id: number | null
  map_index: number | null
  map_count: number | null
}

export type PathDirection = 'north' | 'south' | 'east' | 'west'

/** One map visit of the route; direction is the move to the NEXT map (null on the last). */
export type PathStep = {
  map_id: number
  world_map: number
  pos_x: number
  pos_y: number
  item_ids: number[]
  /** Planned harvest stop (optimizer waypoint); false = walk pass-through, which may still hold bonus resources. */
  is_waypoint: boolean
  direction: PathDirection | null
}

/** The generated route: steps/maps/resources counts + the ordered steps. */
export type PathRoute = {
  maps: PathStep[]
  /** Distinct harvest waypoints (the ≤30 cap); walk pass-throughs/revisits excluded. */
  step_count: number
  /** Every route entry, transit maps included. */
  map_count: number
  /** Harvest nodes (Σ dofus-maps counts) over the covered harvest maps. */
  resource_count: number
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
  return apiRequest<DashboardRow[]>('/api/dashboard')
}

export function getWorlds(): Promise<WorldView[]> {
  return apiRequest<WorldView[]>('/api/viewer/worlds')
}

export function getViewerResources(job?: string): Promise<ViewerResource[]> {
  const query = job != null ? `?job=${encodeURIComponent(job)}` : ''
  return apiRequest<ViewerResource[]>(`/api/viewer/resources${query}`)
}

export function getJobs(): Promise<string[]> {
  return apiRequest<string[]>('/api/viewer/jobs')
}

export function getHarvest(world: number): Promise<HarvestPosition[]> {
  return apiRequest<HarvestPosition[]>(`/api/viewer/harvest/${world}`)
}

export function getMapAt(world: number, x: number, y: number): Promise<MapAt> {
  const query = new URLSearchParams({ world: String(world), x: String(x), y: String(y) })
  return apiRequest<MapAt>(`/api/viewer/map-at?${query}`)
}

export function getReviewResources(): Promise<ReviewResource[]> {
  return apiRequest<ReviewResource[]>('/api/review/resources')
}

export function getReviewRegions(): Promise<Region[]> {
  return apiRequest<Region[]>('/api/review/regions')
}

export function getResourceMaps(itemId: number, region?: number): Promise<ResourceMap[]> {
  const query = region != null ? `?region=${region}` : ''
  return apiRequest<ResourceMap[]>(`/api/review/resources/${itemId}/maps${query}`)
}

export function getMapCells(mapId: number): Promise<MapCells> {
  return apiRequest<MapCells>(`/api/review/maps/${mapId}/cells`)
}

export function getBotRun(): Promise<HarvestRunInfo> {
  return apiRequest<HarvestRunInfo>('/api/bot/runs/current')
}

export function stopBotRun(): Promise<HarvestRunInfo> {
  return apiRequest<HarvestRunInfo>('/api/bot/runs/stop', { method: 'POST' })
}

export function generatePath(world: number, itemIds: number[]): Promise<PathRoute> {
  return apiRequest<PathRoute>('/api/path', {
    method: 'POST',
    body: JSON.stringify({ world, item_ids: itemIds }),
  })
}

/** Path mode of POST /api/bot/runs: the generated steps + the global resource selection. */
export function startPathBotRun(path: PathStep[], itemIds: number[]): Promise<HarvestRunInfo> {
  return apiRequest<HarvestRunInfo>('/api/bot/runs', {
    method: 'POST',
    body: JSON.stringify({ path, item_ids: itemIds }),
  })
}

export function associateCell(
  mapId: number,
  cellId: number,
  itemId: number,
): Promise<AssociateResult> {
  return apiRequest<AssociateResult>(`/api/review/maps/${mapId}/cells/${cellId}/associate`, {
    method: 'POST',
    body: JSON.stringify({ item_id: itemId }),
  })
}
