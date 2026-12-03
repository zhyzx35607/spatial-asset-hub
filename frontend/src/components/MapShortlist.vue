<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  featureGeometryType,
  featureIntersectsBounds,
  getCollectionBounds,
  getFeatureBounds,
  toCompactAssetCsv,
} from '../utils/assetGeoJson'
import type { AssetFeature, AssetFeatureCollection, Bounds } from '../utils/assetGeoJson'
import demoAssetsText from '../data/demo-assets.geojson?raw'

const WIDTH = 900
const HEIGHT = 520
const MAP_PADDING = 34
const EMPTY_BOUNDS: Bounds = { west: -180, south: -90, east: 180, north: 90 }

type Position = readonly number[]
type ScreenPoint = { x: number; y: number }
type AssetRow = { feature: AssetFeature; index: number; id: string; label: string }
type RawGeometry = { type?: unknown; coordinates?: unknown }

function isPosition(value: unknown): value is Position {
  return Array.isArray(value) && value.length >= 2 && Number.isFinite(value[0]) && Number.isFinite(value[1])
}

function isRing(value: unknown): value is Position[] {
  return Array.isArray(value) && value.length >= 4 && value.every(isPosition) &&
    value[0][0] === value[value.length - 1][0] && value[0][1] === value[value.length - 1][1]
}

function isValidGeometry(value: unknown): value is AssetFeature['geometry'] {
  if (typeof value !== 'object' || value === null) return false
  const geometry = value as RawGeometry
  if (!Array.isArray(geometry.coordinates)) return false
  switch (geometry.type) {
    case 'Point': return isPosition(geometry.coordinates)
    case 'MultiPoint': return geometry.coordinates.length > 0 && geometry.coordinates.every(isPosition)
    case 'Polygon': return geometry.coordinates.length > 0 && geometry.coordinates.every(isRing)
    case 'MultiPolygon': return geometry.coordinates.length > 0 && geometry.coordinates.every(
      (polygon) => Array.isArray(polygon) && polygon.length > 0 && polygon.every(isRing),
    )
    default: return false
  }
}

const collection = ref<AssetFeatureCollection | null>(null)
const selectedIndices = ref<number[]>([])
const activeIndex = ref<number | null>(null)
const propertyKey = ref('')
const propertyValue = ref('')
const selectionBounds = ref<Bounds | null>(null)
const drawMode = ref(false)
const isDrawing = ref(false)
const drawingStart = ref<ScreenPoint | null>(null)
const drawingCurrent = ref<ScreenPoint | null>(null)
const errorMessage = ref('')
const fileInput = ref<HTMLInputElement | null>(null)

const propertyKeys = computed(() => {
  const keys = new Set<string>()
  for (const feature of collection.value?.features ?? []) {
    for (const key of Object.keys(feature.properties ?? {})) keys.add(key)
  }
  return [...keys].sort((a, b) => a.localeCompare(b))
})

const rows = computed<AssetRow[]>(() => (collection.value?.features ?? []).map((feature, index) => ({
  feature,
  index,
  id: recordId(feature, index),
  label: recordLabel(feature, index),
})))

const filteredRows = computed(() => {
  const query = propertyValue.value.trim().toLocaleLowerCase()
  if (!propertyKey.value || !query) return rows.value
  return rows.value.filter(({ feature }) => {
    const value = feature.properties?.[propertyKey.value]
    return value !== undefined && String(value).toLocaleLowerCase().includes(query)
  })
})

const selectedRows = computed(() => rows.value.filter((row) => selectedIndices.value.includes(row.index)))
const activeFeature = computed(() => activeIndex.value === null ? null : collection.value?.features[activeIndex.value] ?? null)
const activeLabel = computed(() => activeIndex.value === null ? '' : recordLabel(activeFeature.value, activeIndex.value))
const frame = computed(() => makeFrame(collection.value ? getCollectionBounds(collection.value) : EMPTY_BOUNDS))
const selectionRectangle = computed(() => {
  if (!isDrawing.value || !drawingStart.value || !drawingCurrent.value) return null
  const left = Math.min(drawingStart.value.x, drawingCurrent.value.x)
  const top = Math.min(drawingStart.value.y, drawingCurrent.value.y)
  return {
    x: left,
    y: top,
    width: Math.abs(drawingCurrent.value.x - drawingStart.value.x),
    height: Math.abs(drawingCurrent.value.y - drawingStart.value.y),
  }
})

const renderRows = computed(() => filteredRows.value.map((row) => {
  const geometry = row.feature.geometry
  const geometryType = featureGeometryType(row.feature)
  const points = geometryType === 'Point'
    ? [geometry.coordinates as Position]
    : geometryType === 'MultiPoint'
      ? geometry.coordinates as Position[]
      : []
  const polygons = geometryType === 'Polygon'
    ? [geometry.coordinates as Position[][]]
    : geometryType === 'MultiPolygon'
      ? geometry.coordinates as Position[][][]
      : []
  const fallbackBounds = getFeatureBounds(row.feature)
  const fallbackPoint = projectPosition([
    (fallbackBounds.west + fallbackBounds.east) / 2,
    (fallbackBounds.south + fallbackBounds.north) / 2,
  ])

  return {
    ...row,
    geometryType,
    points: points.map(projectPosition),
    polygons: polygons.map((rings) => rings.map((ring) => ring.map(projectPosition))),
    fallbackPoint,
  }
}))

function recordId(feature: AssetFeature, index: number): string {
  const value = feature.id ?? feature.properties?.asset_id ?? feature.properties?.id
  return value === undefined || value === null ? String(index + 1) : String(value)
}

function domId(value: string): string {
  return value.replace(/[^a-zA-Z0-9_-]/g, '-')
}

function recordLabel(feature: AssetFeature | null | undefined, index: number): string {
  const properties = feature?.properties ?? {}
  for (const key of ['name', 'asset_name', 'title', 'label']) {
    const value = properties[key]
    if (value !== undefined && value !== null && String(value).trim()) return String(value)
  }
  const id = feature ? recordId(feature, index) : String(index + 1)
  return `Asset ${id}`
}

function makeFrame(bounds: Bounds) {
  const spanX = Math.max(bounds.east - bounds.west, 1e-9)
  const spanY = Math.max(bounds.north - bounds.south, 1e-9)
  const scale = Math.min(
    (WIDTH - MAP_PADDING * 2) / spanX,
    (HEIGHT - MAP_PADDING * 2) / spanY,
  )
  const offsetX = (WIDTH - spanX * scale) / 2
  const offsetY = (HEIGHT - spanY * scale) / 2
  return { bounds, scale, offsetX, offsetY }
}

function projectPosition(position: Position): [number, number] {
  const [x, y] = position
  const current = frame.value
  return [
    current.offsetX + ((x ?? 0) - current.bounds.west) * current.scale,
    HEIGHT - current.offsetY - ((y ?? 0) - current.bounds.south) * current.scale,
  ]
}

function toScreenPoint(event: PointerEvent): ScreenPoint {
  const svg = event.currentTarget as SVGSVGElement
  const bounds = svg.getBoundingClientRect()
  return {
    x: ((event.clientX - bounds.left) / bounds.width) * WIDTH,
    y: ((event.clientY - bounds.top) / bounds.height) * HEIGHT,
  }
}

function toMapPosition(point: ScreenPoint): [number, number] {
  const current = frame.value
  return [
    current.bounds.west + (point.x - current.offsetX) / current.scale,
    current.bounds.south + (HEIGHT - current.offsetY - point.y) / current.scale,
  ]
}

function beginRectangle(event: PointerEvent) {
  if (!drawMode.value || !collection.value || (event.pointerType === 'mouse' && event.button !== 0)) return
  event.preventDefault()
  const svg = event.currentTarget as SVGSVGElement
  svg.setPointerCapture?.(event.pointerId)
  drawingStart.value = toScreenPoint(event)
  drawingCurrent.value = drawingStart.value
  isDrawing.value = true
}

function moveRectangle(event: PointerEvent) {
  if (isDrawing.value) drawingCurrent.value = toScreenPoint(event)
}

function finishRectangle(event: PointerEvent) {
  if (!isDrawing.value || !drawingStart.value) return
  const end = toScreenPoint(event)
  const start = drawingStart.value
  isDrawing.value = false
  drawingCurrent.value = end
  if (Math.abs(start.x - end.x) < 3 || Math.abs(start.y - end.y) < 3) {
    drawingStart.value = null
    drawingCurrent.value = null
    return
  }

  const first = toMapPosition(start)
  const last = toMapPosition(end)
  const bounds: Bounds = {
    west: Math.min(first[0], last[0]),
    south: Math.min(first[1], last[1]),
    east: Math.max(first[0], last[0]),
    north: Math.max(first[1], last[1]),
  }
  selectionBounds.value = bounds
  const matching = filteredRows.value
    .filter(({ feature }) => featureIntersectsBounds(feature, bounds))
    .map(({ index }) => index)
  selectedIndices.value = [...new Set([...selectedIndices.value, ...matching])]
  drawingStart.value = null
  drawingCurrent.value = null
}

function cancelRectangle() {
  isDrawing.value = false
  drawingStart.value = null
  drawingCurrent.value = null
}

function toggleSelected(index: number) {
  selectedIndices.value = selectedIndices.value.includes(index)
    ? selectedIndices.value.filter((selected) => selected !== index)
    : [...selectedIndices.value, index]
}

function clearSelectionArea() {
  selectionBounds.value = null
  drawMode.value = false
}

function openRecord(index: number) {
  activeIndex.value = index
}

function clearShortlist() {
  selectedIndices.value = []
}

function selectVisible() {
  selectedIndices.value = [...new Set([
    ...selectedIndices.value,
    ...filteredRows.value.map(({ index }) => index),
  ])]
}

function loadCollection(value: unknown) {
  const parsed = value as AssetFeatureCollection
  if (!parsed || parsed.type !== 'FeatureCollection' || !Array.isArray(parsed.features)) {
    throw new Error('Choose a GeoJSON FeatureCollection.')
  }
  if (parsed.features.some((feature) => !feature || !isValidGeometry(feature.geometry))) {
    throw new Error('Each feature needs a valid Point, MultiPoint, Polygon or MultiPolygon geometry.')
  }
  collection.value = parsed
  selectedIndices.value = []
  activeIndex.value = null
  propertyKey.value = ''
  propertyValue.value = ''
  selectionBounds.value = null
  drawMode.value = false
  errorMessage.value = ''
}

async function loadSample() {
  errorMessage.value = ''
  try {
    loadCollection(JSON.parse(demoAssetsText))
  } catch (error) {
    errorMessage.value = (error as Error).message || 'The sample GeoJSON could not be loaded.'
  }
}

async function importFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  errorMessage.value = ''
  try {
    loadCollection(JSON.parse(await file.text()))
  } catch (error) {
    errorMessage.value = (error as Error).message || 'Could not read this GeoJSON file.'
  } finally {
    input.value = ''
  }
}

function downloadFile(contents: string, fileName: string, mimeType: string) {
  const blob = new Blob([contents], { type: mimeType })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = fileName
  link.click()
  URL.revokeObjectURL(url)
}

function exportGeoJson() {
  if (!collection.value) return
  const selected = rows.value
    .filter(({ index }) => selectedIndices.value.includes(index))
    .map(({ feature }) => feature)
  const output: AssetFeatureCollection = { ...collection.value, features: selected }
  downloadFile(`${JSON.stringify(output, null, 2)}\n`, 'asset-shortlist.geojson', 'application/geo+json')
}

function exportCsv() {
  const selected = rows.value
    .filter(({ index }) => selectedIndices.value.includes(index))
    .map(({ feature }) => feature)
  downloadFile(toCompactAssetCsv(selected), 'asset-shortlist.csv', 'text/csv;charset=utf-8')
}
</script>

<template>
  <section class="asset-shortlist">
    <header class="asset-header">
      <div>
        <p class="eyebrow">SPATIAL ASSET HUB</p>
        <h2>Find assets on the map</h2>
        <p class="asset-intro">Import a GeoJSON collection, filter records, and draw a rectangle to build a shareable shortlist.</p>
      </div>
      <div class="asset-import-actions">
        <button class="button button-secondary" data-testid="asset-sample-load" type="button" @click="loadSample">Load demo collection</button>
        <input
          id="asset-geojson-file"
          ref="fileInput"
          class="visually-hidden"
          data-testid="asset-file-input"
          type="file"
          accept=".geojson,.json,application/geo+json,application/json"
          @change="importFile"
        >
        <label class="button button-primary file-button" for="asset-geojson-file">Import GeoJSON</label>
      </div>
    </header>

    <p v-if="errorMessage" class="asset-message asset-error" role="alert">{{ errorMessage }}</p>

    <section v-if="!collection" class="asset-empty panel-card">
      <span class="empty-glyph" aria-hidden="true">⌖</span>
      <h3>Start with a GeoJSON collection</h3>
      <p>Point and polygon features appear on the local map. No map tiles or network connection are required.</p>
    </section>

    <template v-else>
      <section class="asset-controls panel-card" aria-label="Asset search controls">
        <div class="filter-control">
          <label for="asset-property-key">Filter property</label>
          <select id="asset-property-key" v-model="propertyKey" data-testid="asset-property-key">
            <option value="">All properties</option>
            <option v-for="key in propertyKeys" :key="key" :value="key">{{ key }}</option>
          </select>
          <input
            v-model="propertyValue"
            data-testid="asset-property-value"
            type="search"
            :disabled="!propertyKey"
            :placeholder="propertyKey ? `Find ${propertyKey}` : 'Choose a property first'"
            aria-label="Filter value"
          >
        </div>
        <div class="map-tools">
          <span class="result-count"><strong>{{ filteredRows.length }}</strong> of {{ rows.length }} records</span>
          <button class="text-button" data-testid="asset-select-visible" type="button" :disabled="!filteredRows.length" @click="selectVisible">Select filtered</button>
          <button
            class="button"
            :class="drawMode ? 'button-active' : 'button-secondary'"
            data-testid="asset-draw-mode"
            type="button"
            :aria-pressed="drawMode"
            @click="drawMode = !drawMode"
          >{{ drawMode ? 'Drag on map to select' : 'Draw rectangle' }}</button>
          <button class="text-button" data-testid="asset-clear-area" type="button" :disabled="!selectionBounds" @click="clearSelectionArea">Clear area</button>
        </div>
      </section>

      <div class="asset-workspace">
        <section class="map-column">
          <div class="map-heading">
            <div>
              <h3>Map</h3>
              <p>Offline canvas · {{ selectionBounds ? 'rectangle applied' : 'all locations' }}</p>
            </div>
            <span class="map-legend"><i aria-hidden="true"></i> {{ selectedIndices.length }} shortlisted</span>
          </div>
          <div class="map-canvas-wrap" :class="{ 'is-drawing': drawMode }">
            <svg
              class="asset-map"
              data-testid="asset-map"
              :data-bounds="`${frame.bounds.west},${frame.bounds.south},${frame.bounds.east},${frame.bounds.north}`"
              viewBox="0 0 900 520"
              role="img"
              aria-label="Interactive map of imported assets"
              @pointerdown="beginRectangle"
              @pointermove="moveRectangle"
              @pointerup="finishRectangle"
              @pointercancel="cancelRectangle"
            >
              <defs>
                <pattern id="map-grid" width="44" height="44" patternUnits="userSpaceOnUse">
                  <path d="M 44 0 L 0 0 0 44" fill="none" stroke="#e4e9e7" stroke-width="1" />
                </pattern>
              </defs>
              <rect width="900" height="520" fill="#f4f7f4" />
              <rect width="900" height="520" fill="url(#map-grid)" />
              <text x="22" y="30" class="map-caption">LOCAL MAP · NO TILES REQUIRED</text>
              <g v-for="row in renderRows" :key="row.index" class="map-feature" :class="{ selected: selectedIndices.includes(row.index), active: activeIndex === row.index }" :data-asset-id="row.id" @click.stop="!drawMode && openRecord(row.index)">
                <template v-if="row.geometryType === 'Point' || row.geometryType === 'MultiPoint'">
                  <g v-for="(point, pointIndex) in row.points" :key="pointIndex" class="point-mark">
                    <circle :cx="point[0]" :cy="point[1]" r="12" class="point-halo" />
                    <circle :cx="point[0]" :cy="point[1]" r="6.5" class="point-dot" />
                  </g>
                </template>
                <template v-else-if="row.polygons.length">
                  <path
                    v-for="(rings, polygonIndex) in row.polygons"
                    :key="polygonIndex"
                    :d="rings.map((ring) => ring.length ? `M ${ring.map((point) => `${point[0]} ${point[1]}`).join(' L ')} Z` : '').join(' ')"
                    class="polygon-shape"
                    fill-rule="evenodd"
                  />
                </template>
                <g v-else class="fallback-mark">
                  <circle :cx="row.fallbackPoint[0]" :cy="row.fallbackPoint[1]" r="8" />
                  <title>{{ row.geometryType }} · {{ row.label }}</title>
                </g>
                <title>{{ row.label }} · {{ row.geometryType }}</title>
              </g>
              <rect
                v-if="selectionBounds"
                :x="projectPosition([selectionBounds.west, selectionBounds.north])[0]"
                :y="projectPosition([selectionBounds.west, selectionBounds.north])[1]"
                :width="Math.max(0, (selectionBounds.east - selectionBounds.west) * frame.scale)"
                :height="Math.max(0, (selectionBounds.north - selectionBounds.south) * frame.scale)"
                class="selection-area"
                pointer-events="none"
              />
              <rect v-if="selectionRectangle" v-bind="selectionRectangle" class="selection-area draft" pointer-events="none" />
              <text x="22" y="498" class="map-footnote">{{ drawMode ? 'Click and drag to select assets in a rectangular area' : 'Select a result to open its source record' }}</text>
            </svg>
          </div>
          <div class="map-helper"><span class="offline-dot"></span> {{ selectionBounds ? 'Assets intersecting the drawn area are selected' : 'Selection works offline' }}</div>
        </section>

        <aside class="results-column">
          <div class="map-heading results-heading">
            <div>
              <h3>Results</h3>
              <p>Filtered assets</p>
            </div>
          </div>
          <div class="result-list" data-testid="result-list">
            <article v-for="row in filteredRows" :key="row.index" class="asset-card" :class="{ active: activeIndex === row.index }" :data-testid="`asset-card-${domId(row.id)}`">
              <button class="asset-card-main" type="button" :aria-label="`Open ${row.label} record`" @click="openRecord(row.index)">
                <span class="asset-type-icon" :class="featureGeometryType(row.feature).toLowerCase()">{{ featureGeometryType(row.feature) === 'Point' || featureGeometryType(row.feature) === 'MultiPoint' ? '●' : '⬡' }}</span>
                <span class="asset-card-copy"><strong>{{ row.label }}</strong><small>{{ featureGeometryType(row.feature) }}<template v-if="row.feature.properties?.category"> · {{ row.feature.properties.category }}</template></small></span>
                <span class="record-chevron" aria-hidden="true">›</span>
              </button>
              <button
                class="shortlist-toggle"
                :data-testid="`asset-select-${domId(row.id)}`"
                type="button"
                :aria-pressed="selectedIndices.includes(row.index)"
                @click="toggleSelected(row.index)"
              >{{ selectedIndices.includes(row.index) ? 'Selected' : 'Add to shortlist' }}</button>
            </article>
            <p v-if="!filteredRows.length" class="no-results">No assets match this filter.</p>
          </div>

          <section class="shortlist-panel" data-testid="shortlist">
            <div class="shortlist-heading">
              <div><h3>Shortlist <span>{{ selectedRows.length }}</span></h3><p>Ready to share</p></div>
              <button class="text-button" type="button" :disabled="!selectedRows.length" @click="clearShortlist">Clear</button>
            </div>
            <ul v-if="selectedRows.length" class="shortlist-items" data-testid="asset-selected-list">
              <li v-for="row in selectedRows" :key="row.index">
                <button type="button" class="shortlist-item-link" @click="openRecord(row.index)">{{ row.label }}</button>
                <button class="remove-selected" type="button" :aria-label="`Remove ${row.label} from shortlist`" @click="toggleSelected(row.index)">×</button>
              </li>
            </ul>
            <p v-else class="shortlist-empty" data-testid="asset-selected-list">Select assets from results or draw an area on the map.</p>
            <div class="export-actions">
              <button class="button button-primary" data-testid="asset-export-geojson" type="button" :disabled="!selectedRows.length" @click="exportGeoJson">Export GeoJSON</button>
              <button class="button button-secondary" data-testid="asset-export-csv" type="button" :disabled="!selectedRows.length" @click="exportCsv">CSV index</button>
            </div>
          </section>
        </aside>
      </div>

      <section v-if="activeFeature" class="record-panel panel-card" data-testid="source-record" aria-live="polite">
        <div class="record-heading">
          <div><p class="eyebrow">SOURCE RECORD</p><h3>{{ activeLabel }}</h3></div>
          <button class="text-button" type="button" @click="activeIndex = null">Close</button>
        </div>
        <dl class="record-properties">
          <div v-for="([key, value]) in Object.entries(activeFeature.properties ?? {})" :key="key">
            <dt>{{ key }}</dt><dd>{{ typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value ?? '—') }}</dd>
          </div>
          <div><dt>Geometry</dt><dd>{{ featureGeometryType(activeFeature) }}</dd></div>
        </dl>
        <details class="raw-record">
          <summary>Open original GeoJSON record</summary>
          <pre>{{ JSON.stringify(activeFeature, null, 2) }}</pre>
        </details>
      </section>
    </template>
  </section>
</template>

<style scoped>
.asset-shortlist { color: #172b28; }
.asset-header { display: flex; justify-content: space-between; align-items: flex-end; gap: 24px; margin: 4px 0 18px; }
.asset-header h2 { margin: 3px 0 5px; font-size: clamp(24px, 3vw, 34px); letter-spacing: -.04em; }
.eyebrow { margin: 0; color: #68817b; font-size: 10px; font-weight: 800; letter-spacing: .14em; }
.asset-intro { max-width: 650px; margin: 0; color: #70817d; font-size: 13px; line-height: 1.55; }
.asset-import-actions, .map-tools, .export-actions { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
.button { min-height: 36px; border: 1px solid transparent; border-radius: 8px; padding: 8px 13px; font: inherit; font-size: 12px; font-weight: 700; cursor: pointer; transition: background .15s, border-color .15s, transform .15s; }
.button:active:not(:disabled) { transform: translateY(1px); }
.button:disabled { opacity: .45; cursor: not-allowed; }
.button-primary { color: #fff; background: #176a59; }
.button-primary:hover:not(:disabled) { background: #0f5546; }
.button-secondary { color: #31534b; background: #fff; border-color: #d8e2dd; }
.button-secondary:hover:not(:disabled) { border-color: #8ca69e; background: #f8fbf9; }
.button-active { color: #fff; background: #b55f37; }
.file-button { display: inline-flex; align-items: center; cursor: pointer; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; clip-path: inset(50%); }
.visually-hidden:focus-visible + .file-button { outline: 3px solid #89b4a9; }
.panel-card { border: 1px solid #e1e8e4; border-radius: 12px; background: #fff; }
.asset-message { margin: 0 0 14px; padding: 10px 13px; border-radius: 8px; font-size: 12px; }
.asset-error { color: #9a3329; border: 1px solid #edc3bf; background: #fff5f3; }
.asset-empty { min-height: 260px; display: grid; place-content: center; justify-items: center; padding: 30px; text-align: center; }
.empty-glyph { display: grid; width: 44px; height: 44px; place-items: center; border-radius: 50%; color: #176a59; background: #e7f3ef; font-size: 26px; }
.asset-empty h3 { margin: 13px 0 5px; font-size: 16px; }
.asset-empty p { max-width: 430px; margin: 0; color: #71817c; font-size: 12.5px; line-height: 1.6; }
.asset-controls { display: flex; align-items: flex-end; justify-content: space-between; gap: 18px; padding: 13px 15px; }
.filter-control { display: grid; grid-template-columns: max-content minmax(130px, 190px) minmax(180px, 250px); align-items: center; gap: 9px; }
.filter-control label { color: #50625d; font-size: 11px; font-weight: 700; }
.filter-control select, .filter-control input { min-width: 0; height: 35px; border: 1px solid #d9e2de; border-radius: 7px; padding: 0 10px; color: #253b35; background: #fff; font: inherit; font-size: 12px; }
.filter-control input:disabled { color: #99a8a3; background: #f6f8f7; }
.result-count { margin-right: 4px; color: #778681; font-size: 11px; white-space: nowrap; }
.result-count strong { color: #29443c; }
.text-button { border: 0; padding: 5px; color: #698079; background: transparent; font: inherit; font-size: 11px; font-weight: 700; cursor: pointer; }
.text-button:hover:not(:disabled) { color: #176a59; }
.text-button:disabled { color: #b4bfbb; cursor: not-allowed; }
.asset-workspace { display: grid; grid-template-columns: minmax(0, 1.75fr) minmax(290px, .75fr); gap: 15px; margin-top: 14px; align-items: stretch; }
.map-column, .results-column { min-width: 0; overflow: hidden; border: 1px solid #e1e8e4; border-radius: 12px; background: #fff; }
.map-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 14px 16px 11px; }
.map-heading h3, .shortlist-heading h3 { margin: 0; color: #253c35; font-size: 14px; letter-spacing: -.01em; }
.map-heading p, .shortlist-heading p { margin: 3px 0 0; color: #82908c; font-size: 10px; }
.map-legend { display: inline-flex; align-items: center; gap: 6px; color: #6c7f78; font-size: 10px; }
.map-legend i, .offline-dot { width: 8px; height: 8px; border-radius: 50%; background: #c46d43; }
.map-canvas-wrap { padding: 0 9px; }
.map-canvas-wrap.is-drawing { cursor: crosshair; }
.asset-map { display: block; width: 100%; aspect-ratio: 900 / 520; border: 1px solid #e3eae6; border-radius: 9px; touch-action: none; user-select: none; }
.map-caption, .map-footnote { fill: #82938d; font: 700 9px Inter, sans-serif; letter-spacing: .1em; }
.map-footnote { font-weight: 500; letter-spacing: 0; }
.map-feature { cursor: pointer; }
.point-halo { fill: #fff; stroke: #a3c4b9; stroke-width: 1.5; }
.point-dot { fill: #388a74; stroke: #fff; stroke-width: 1.5; }
.map-feature.selected .point-halo { fill: #f9e8de; stroke: #c46d43; stroke-width: 2; }
.map-feature.selected .point-dot { fill: #b85f37; }
.map-feature.active .point-halo { stroke: #203d35; stroke-width: 2.5; }
.polygon-shape { fill: #78ae9d; fill-opacity: .42; stroke: #41836e; stroke-width: 2; stroke-linejoin: round; vector-effect: non-scaling-stroke; }
.map-feature.selected .polygon-shape { fill: #d88458; fill-opacity: .48; stroke: #ae5932; stroke-width: 3; }
.map-feature.active .polygon-shape { stroke: #203d35; stroke-width: 3.5; }
.fallback-mark circle { fill: #528b7b; stroke: #fff; stroke-width: 2; }
.selection-area { fill: #d37b4d; fill-opacity: .1; stroke: #b55f37; stroke-width: 2; stroke-dasharray: 7 5; vector-effect: non-scaling-stroke; }
.selection-area.draft { fill-opacity: .06; }
.map-helper { display: flex; align-items: center; gap: 6px; padding: 9px 3px 2px; color: #7a8984; font-size: 10px; }
.offline-dot { width: 6px; height: 6px; background: #59977f; }
.results-column { display: flex; flex-direction: column; }
.results-heading { padding-bottom: 12px; }
.result-list { max-height: 334px; min-height: 160px; overflow: auto; padding: 0 10px; }
.asset-card { margin: 0 0 7px; padding: 8px 9px; border: 1px solid #e7ece9; border-radius: 9px; background: #fff; transition: border-color .15s, background .15s; }
.asset-card.active { border-color: #8fb4a8; background: #f7fbf9; }
.asset-card-main { display: flex; align-items: center; width: 100%; gap: 9px; border: 0; padding: 0; text-align: left; color: inherit; background: transparent; cursor: pointer; }
.asset-type-icon { display: grid; flex: 0 0 29px; width: 29px; height: 29px; place-items: center; border-radius: 8px; color: #337c68; background: #e8f2ee; font-size: 11px; }
.asset-type-icon.polygon, .asset-type-icon.multipolygon { color: #a85732; background: #f8eee8; }
.asset-card-copy { display: flex; flex: 1; min-width: 0; flex-direction: column; gap: 3px; }
.asset-card-copy strong { overflow: hidden; color: #2b413a; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
.asset-card-copy small { color: #84918c; font-size: 9px; }
.record-chevron { color: #92a09b; font-size: 19px; }
.shortlist-toggle { margin: 7px 0 0 38px; border: 0; padding: 0; color: #628077; background: transparent; font: inherit; font-size: 9px; font-weight: 700; cursor: pointer; }
.shortlist-toggle:hover { color: #b65e37; }
.no-results { padding: 15px 5px; color: #899590; font-size: 11px; text-align: center; }
.shortlist-panel { margin-top: auto; border-top: 1px solid #e8eeeb; padding: 13px 14px 14px; background: #fbfcfb; }
.shortlist-heading { display: flex; justify-content: space-between; align-items: flex-start; }
.shortlist-heading h3 span { display: inline-grid; min-width: 18px; height: 18px; place-items: center; margin-left: 4px; border-radius: 10px; color: #fff; background: #397a68; font-size: 9px; vertical-align: 1px; }
.shortlist-items { display: grid; gap: 5px; max-height: 126px; overflow: auto; margin: 11px 0; padding: 0; list-style: none; }
.shortlist-items li { display: flex; align-items: center; justify-content: space-between; min-width: 0; border-radius: 6px; padding: 5px 7px; background: #f0f5f2; }
.shortlist-item-link { overflow: hidden; border: 0; padding: 0; color: #38584e; background: transparent; font: inherit; font-size: 10px; text-align: left; text-overflow: ellipsis; white-space: nowrap; cursor: pointer; }
.remove-selected { border: 0; padding: 0 3px; color: #879790; background: transparent; font: inherit; font-size: 16px; line-height: 1; cursor: pointer; }
.shortlist-empty { margin: 10px 0 12px; color: #899690; font-size: 10px; line-height: 1.5; }
.export-actions { display: grid; grid-template-columns: 1fr auto; }
.export-actions .button { padding: 7px 9px; font-size: 10px; }
.record-panel { margin-top: 14px; padding: 15px 17px; }
.record-heading { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }
.record-heading h3 { margin: 4px 0 0; color: #243f36; font-size: 16px; }
.record-properties { display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr)); gap: 9px; margin: 14px 0; }
.record-properties div { min-width: 0; border-radius: 7px; padding: 8px 9px; background: #f5f8f6; }
.record-properties dt { margin-bottom: 4px; color: #809089; font-size: 9px; }
.record-properties dd { overflow-wrap: anywhere; margin: 0; color: #324b42; font-size: 11px; font-weight: 600; }
.raw-record { color: #49655a; font-size: 11px; }
.raw-record summary { cursor: pointer; font-weight: 700; }
.raw-record pre { max-height: 300px; overflow: auto; border-radius: 8px; padding: 12px; color: #e1eee7; background: #20352e; font-size: 10px; line-height: 1.5; }
@media (max-width: 900px) {
  .asset-controls { align-items: stretch; flex-direction: column; }
  .map-tools { justify-content: space-between; }
  .asset-workspace { grid-template-columns: minmax(0, 1.35fr) minmax(250px, .85fr); }
}
@media (max-width: 690px) {
  .asset-header { align-items: flex-start; flex-direction: column; }
  .asset-import-actions { width: 100%; }
  .filter-control { grid-template-columns: 1fr 1fr; }
  .filter-control label { grid-column: 1 / -1; }
  .asset-workspace { grid-template-columns: 1fr; }
  .results-column { min-height: 380px; }
  .result-list { max-height: 260px; }
}
</style>
