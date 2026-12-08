<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import { roomAuditApi } from '../services/roomAuditApi'
import type { CatalogAsset } from '../types/roomAudit'
import type { Floor, FloorplanPin, FloorplanRecord, Room } from '../types/spatial'

const props = defineProps<{
  live: boolean
  floors: Floor[]
  rooms: Room[]
  selectedFloorId: number
  initialAssetId: string | null
}>()

const emit = defineEmits<{
  (event: 'select-floor', floorId: number): void
}>()

const floorplan = ref<FloorplanRecord | null>(null)
const imageVersion = ref(0)
const selectedFloorId = ref(props.selectedFloorId)
const selectedAssetId = ref<string | null>(props.initialAssetId)
const search = ref('')
const assetResults = ref<CatalogAsset[]>([])
const searchingAssets = ref(false)
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const zoom = ref(1)
const panX = ref(0)
const panY = ref(0)
const placementAssetId = ref<string | null>(null)
const activePinId = ref<number | null>(null)
const reviewPending = ref(false)
const reviewedPinIds = ref<number[]>([])
const stageRef = ref<HTMLElement | null>(null)
const stageAspectRatio = ref(1.6)
const previewUrl = ref<string | null>(null)
const previewAspectRatio = ref(1.6)
const replacementFile = ref<File | null>(null)
const dragPinId = ref<number | null>(null)
const draggedPosition = ref<{ x: number; y: number } | null>(null)
const isPanning = ref(false)
const panStart = ref<{ x: number; y: number; panX: number; panY: number } | null>(null)
let loadSequence = 0
let assetSearchSequence = 0
let assetSearchTimer: ReturnType<typeof setTimeout> | null = null

const currentFloor = computed(() => props.floors.find((floor) => floor.id === selectedFloorId.value) ?? null)
const floorplanImageUrl = computed(() => {
  if (!floorplan.value) return ''
  const separator = floorplan.value.image_url.includes('?') ? '&' : '?'
  return `${floorplan.value.image_url}${separator}v=${imageVersion.value}`
})
const activeAsset = computed(() => assetResults.value.find((asset) => asset.asset_id === selectedAssetId.value)
  ?? pins.value.find((pin) => pin.asset_id === selectedAssetId.value)?.asset
  ?? null)
const pins = computed(() => floorplan.value?.pins ?? [])
const pinByAsset = computed(() => new Map(pins.value.map((pin) => [pin.asset_id, pin])))
const displayedPinPosition = computed(() => {
  const positions = new Map<number, { x: number; y: number }>()
  for (const pin of pins.value) positions.set(pin.id, pin.id === dragPinId.value && draggedPosition.value ? draggedPosition.value : { x: pin.x, y: pin.y })
  return positions
})
const stageTransform = computed(() => `translate(${panX.value}px, ${panY.value}px) scale(${zoom.value})`)
const pendingReviews = computed(() => pins.value.filter((pin) => !reviewedPinIds.value.includes(pin.id)).length)

watch(() => props.selectedFloorId, (id) => {
  if (id !== selectedFloorId.value) selectedFloorId.value = id
})

watch(selectedFloorId, (floorId) => {
  emit('select-floor', floorId)
  resetView()
  void loadFloorplan(floorId)
})

watch(() => props.initialAssetId, (assetId) => {
  if (assetId !== null) {
    selectedAssetId.value = assetId
    search.value = assetId
    if (props.live) void focusAsset(assetId)
  } else {
    selectedAssetId.value = null
    activePinId.value = null
    search.value = ''
  }
}, { immediate: true })

watch(() => [props.live, search.value] as const, ([live, query]) => {
  const sequence = ++assetSearchSequence
  if (assetSearchTimer) clearTimeout(assetSearchTimer)
  if (!live || !query.trim()) {
    assetResults.value = []
    searchingAssets.value = false
    return
  }
  assetSearchTimer = setTimeout(() => void searchAssets(query, sequence), 180)
})

watch(() => props.live, (live) => {
  if (live) void loadFloorplan(selectedFloorId.value)
  else floorplan.value = null
}, { immediate: true })

onBeforeUnmount(() => {
  window.removeEventListener('pointermove', movePin)
  window.removeEventListener('pointerup', finishPinMove)
  if (assetSearchTimer) clearTimeout(assetSearchTimer)
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
})

async function searchAssets(query: string, sequence: number) {
  searchingAssets.value = true
  try {
    const results = await roomAuditApi.searchAssets(query.trim())
    if (sequence !== assetSearchSequence) return
    assetResults.value = results
    if (props.initialAssetId && query.trim() === props.initialAssetId) {
      const match = assetResults.value.find((asset) => asset.asset_id === props.initialAssetId)
      if (match) await focusAsset(match.asset_id)
    }
  } catch (err) {
    if (sequence === assetSearchSequence) error.value = (err as Error).message || 'Could not search the asset catalog.'
  } finally {
    if (sequence === assetSearchSequence) searchingAssets.value = false
  }
}

async function loadFloorplan(floorId: number) {
  if (!props.live || !floorId) return
  const sequence = ++loadSequence
  loading.value = true
  error.value = ''
  try {
    const record = await spatialApi.getFloorplan(floorId)
    if (sequence !== loadSequence) return
    floorplan.value = record
    imageVersion.value += 1
    activePinId.value = record?.pins.find((pin) => pin.asset_id === selectedAssetId.value)?.id ?? null
    if (selectedAssetId.value !== null) await focusPinForAsset(selectedAssetId.value)
  } catch (err) {
    if (sequence === loadSequence) error.value = (err as Error).message || 'Could not load this floor plan.'
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}

async function focusAsset(assetId: string) {
  selectedAssetId.value = assetId
  let asset = assetResults.value.find((item) => item.asset_id === assetId)
  if (!asset && props.live) {
    try {
      asset = await roomAuditApi.getAsset(assetId)
      assetResults.value = [asset, ...assetResults.value.filter((item) => item.asset_id !== assetId)]
    } catch (err) {
      error.value = (err as Error).message || 'Could not load this asset.'
      return
    }
  }
  let floorId = asset ? assetFloorId(asset) : null
  if (floorId === null && !pins.value.some((pin) => pin.asset_id === assetId)) {
    try {
      floorId = await findFloorplanForAsset(assetId)
    } catch (err) {
      error.value = (err as Error).message || 'Could not find this asset on a floor plan.'
      return
    }
  }
  if (floorId !== null) {
    if (floorId !== selectedFloorId.value) selectedFloorId.value = floorId
    if (floorplan.value?.floor_id !== floorId) await loadFloorplan(floorId)
    await focusPinForAsset(assetId)
  } else {
    const pin = pins.value.find((item) => item.asset_id === assetId)
    if (pin) {
      activePinId.value = pin.id
      await focusPin(pin)
    }
  }
}

async function findFloorplanForAsset(assetId: string) {
  const records = await Promise.all(props.floors.map((floor) => spatialApi.getFloorplan(floor.id)))
  return records.find((record) => record?.pins.some((pin) => pin.asset_id === assetId))?.floor_id ?? null
}

async function focusPinForAsset(assetId: string) {
  await nextTick()
  const pin = pins.value.find((item) => item.asset_id === assetId)
  if (pin) {
    activePinId.value = pin.id
    await focusPin(pin)
  }
}

async function focusPin(pin: FloorplanPin) {
  selectedAssetId.value = pin.asset_id
  await nextTick()
  const stage = stageRef.value
  if (!stage) return
  const bounds = stage.getBoundingClientRect()
  zoom.value = 2
  panX.value = bounds.width / 2 - pin.x * bounds.width * zoom.value
  panY.value = bounds.height / 2 - pin.y * bounds.height * zoom.value
}

function selectFloor(event: Event) {
  const value = Number((event.target as HTMLSelectElement).value)
  selectedFloorId.value = value
  selectedAssetId.value = null
  activePinId.value = null
  placementAssetId.value = null
  resetView()
}

function selectSearchResult(asset: CatalogAsset) {
  selectedAssetId.value = asset.asset_id
  void focusAsset(asset.asset_id)
}

function startPinPlacement(asset: CatalogAsset) {
  selectedAssetId.value = asset.asset_id
  placementAssetId.value = asset.asset_id
  activePinId.value = null
  const floorId = assetFloorId(asset)
  if (floorId !== null && floorId !== selectedFloorId.value) selectedFloorId.value = floorId
}

function setZoom(value: number) {
  const next = Math.min(4, Math.max(1, value))
  const stage = stageRef.value
  if (stage) {
    const bounds = stage.getBoundingClientRect()
    const centerX = bounds.width / 2
    const centerY = bounds.height / 2
    panX.value = centerX - (centerX - panX.value) * (next / zoom.value)
    panY.value = centerY - (centerY - panY.value) * (next / zoom.value)
  }
  zoom.value = next
}

function resetView() {
  zoom.value = 1
  panX.value = 0
  panY.value = 0
}

function pointAtPointer(event: PointerEvent | MouseEvent) {
  const stage = stageRef.value
  if (!stage) return null
  const bounds = stage.getBoundingClientRect()
  return {
    x: Math.max(0, Math.min(1, (event.clientX - bounds.left - panX.value) / (bounds.width * zoom.value))),
    y: Math.max(0, Math.min(1, (event.clientY - bounds.top - panY.value) / (bounds.height * zoom.value))),
  }
}

async function placePin(event: MouseEvent) {
  if (placementAssetId.value === null || !floorplan.value || saving.value) return
  const point = pointAtPointer(event)
  if (!point) return
  saving.value = true
  error.value = ''
  try {
    const pin = await spatialApi.addFloorplanPin(selectedFloorId.value, {
      asset_id: placementAssetId.value,
      x: point.x,
      y: point.y,
    })
    floorplan.value.pins.push(pin)
    activePinId.value = pin.id
    placementAssetId.value = null
    markPinReviewed(pin.id)
  } catch (err) {
    error.value = (err as Error).message || 'Could not place this pin.'
  } finally {
    saving.value = false
  }
}

function startPan(event: PointerEvent) {
  if (placementAssetId.value !== null || (event.target as HTMLElement).closest('.floorplan-pin')) return
  isPanning.value = true
  panStart.value = { x: event.clientX, y: event.clientY, panX: panX.value, panY: panY.value }
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
}

function pan(event: PointerEvent) {
  if (!isPanning.value || !panStart.value) return
  panX.value = panStart.value.panX + event.clientX - panStart.value.x
  panY.value = panStart.value.panY + event.clientY - panStart.value.y
}

function endPan() {
  isPanning.value = false
  panStart.value = null
}

function startPinMove(event: PointerEvent, pin: FloorplanPin) {
  event.preventDefault()
  event.stopPropagation()
  activePinId.value = pin.id
  selectedAssetId.value = pin.asset_id
  dragPinId.value = pin.id
  draggedPosition.value = { x: pin.x, y: pin.y }
  window.addEventListener('pointermove', movePin)
  window.addEventListener('pointerup', finishPinMove, { once: true })
}

function movePin(event: PointerEvent) {
  if (dragPinId.value === null) return
  draggedPosition.value = pointAtPointer(event)
}

async function finishPinMove() {
  const pin = pins.value.find((item) => item.id === dragPinId.value)
  const point = draggedPosition.value
  window.removeEventListener('pointermove', movePin)
  window.removeEventListener('pointerup', finishPinMove)
  dragPinId.value = null
  draggedPosition.value = null
  if (!pin || !point) return
  saving.value = true
  error.value = ''
  try {
    const updated = await spatialApi.updateFloorplanPin(pin.id, point)
    const index = floorplan.value?.pins.findIndex((item) => item.id === updated.id) ?? -1
    if (index >= 0 && floorplan.value) floorplan.value.pins[index] = updated
    markPinReviewed(updated.id)
  } catch (err) {
    error.value = (err as Error).message || 'Could not save the new pin position.'
    await loadFloorplan(selectedFloorId.value)
  } finally {
    saving.value = false
  }
}

function selectPin(pin: FloorplanPin) {
  activePinId.value = pin.id
  selectedAssetId.value = pin.asset_id
}

async function removePin(pin: FloorplanPin) {
  saving.value = true
  error.value = ''
  try {
    await spatialApi.removeFloorplanPin(pin.id)
    if (floorplan.value) floorplan.value.pins = floorplan.value.pins.filter((item) => item.id !== pin.id)
    activePinId.value = null
    placementAssetId.value = null
    reviewedPinIds.value = reviewedPinIds.value.filter((id) => id !== pin.id)
  } catch (err) {
    error.value = (err as Error).message || 'Could not remove this pin.'
  } finally {
    saving.value = false
  }
}

function markPinReviewed(pinId: number) {
  if (!reviewedPinIds.value.includes(pinId)) reviewedPinIds.value.push(pinId)
}

function markReviewDone() {
  reviewPending.value = false
  reviewedPinIds.value = []
}

async function chooseImage(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  ;(event.target as HTMLInputElement).value = ''
  if (!file) return
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = URL.createObjectURL(file)
  replacementFile.value = file
  const image = new Image()
  image.onload = () => {
    previewAspectRatio.value = image.naturalWidth / image.naturalHeight || 1.6
  }
  image.src = previewUrl.value
  if (!floorplan.value) await saveImage(file)
}

async function confirmImageReplacement() {
  if (!replacementFile.value) return
  await saveImage(replacementFile.value)
}

async function saveImage(file: File) {
  saving.value = true
  error.value = ''
  try {
    floorplan.value = await spatialApi.uploadFloorplan(selectedFloorId.value, file)
    imageVersion.value += 1
    reviewPending.value = floorplan.value.pins.length > 0
    reviewedPinIds.value = []
    placementAssetId.value = null
    activePinId.value = floorplan.value.pins[0]?.id ?? null
    if (floorplan.value.pins[0]) selectedAssetId.value = floorplan.value.pins[0].asset_id
    if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
    previewUrl.value = null
    replacementFile.value = null
    resetView()
  } catch (err) {
    error.value = (err as Error).message || 'Could not upload the floor plan image.'
  } finally {
    saving.value = false
  }
}

function cancelReplacement() {
  replacementFile.value = null
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = null
}

function assetForPin(pin: FloorplanPin) {
  return assetResults.value.find((asset) => asset.asset_id === pin.asset_id) ?? pin.asset ?? null
}

function assetFloorId(asset: CatalogAsset) {
  if (asset.floor_id != null) return asset.floor_id
  if (asset.assigned_room_id === null) return null
  return props.rooms.find((room) => room.id === asset.assigned_room_id)?.floor_id ?? null
}

function assetLocation(asset: CatalogAsset) {
  const mappedAsset = pinByAsset.value.get(asset.asset_id)?.asset
  const floorId = assetFloorId(asset) ?? mappedAsset?.floor_id ?? null
  const floor = floorId === null ? null : props.floors.find((item) => item.id === floorId)
  const building = asset.building_name ?? mappedAsset?.building_name ?? floor?.building_name
  const floorName = asset.floor_label ?? mappedAsset?.floor_label ?? floor?.floor_label
  const room = asset.assigned_room_code ?? asset.assigned_room_name
  return [building, floorName, room].filter(Boolean).join(' · ') || 'Unassigned'
}

function setStageAspectRatio(event: Event) {
  const image = event.currentTarget as HTMLImageElement
  if (image.naturalWidth && image.naturalHeight) {
    stageAspectRatio.value = image.naturalWidth / image.naturalHeight
  }
}

function floorLabel(floor: Floor) {
  return `${floor.building_name} · ${floor.floor_label}`
}
</script>

<template>
  <section class="panel floorplan-locator">
    <header class="locator-header">
      <div>
        <p class="locator-eyebrow">Physical asset location</p>
        <h2>Find assets on the floor plan</h2>
        <p class="locator-description">Search the existing asset catalog, then open its saved pin or place one on the selected floor.</p>
      </div>
      <div class="locator-floor-control">
        <label for="locator-floor">Floor</label>
        <select id="locator-floor" :value="selectedFloorId" :disabled="!floors.length" @change="selectFloor">
          <option v-for="floor in floors" :key="floor.id" :value="floor.id">{{ floorLabel(floor) }}</option>
        </select>
      </div>
    </header>

    <p v-if="error" class="locator-message locator-error" role="alert">{{ error }}</p>
    <p v-if="!live" class="locator-message locator-offline">Connect the live backend to save floor plans and pin positions.</p>

    <div class="locator-layout">
      <section class="locator-map-column" aria-label="Floor plan viewer">
        <div v-if="replacementFile && floorplan" class="replacement-review" role="dialog" aria-label="Review replacement floor plan">
          <div class="replacement-copy">
            <div>
              <strong>Review pin positions on the replacement image</strong>
              <p>Existing pins stay at the same relative coordinates. Check their positions on this preview before replacing the saved image.</p>
            </div>
            <div class="replacement-actions">
              <button class="locator-button locator-secondary" type="button" @click="cancelReplacement">Cancel</button>
              <button class="locator-button locator-primary" type="button" :disabled="saving" @click="confirmImageReplacement">{{ saving ? 'Saving…' : 'Replace and review pins' }}</button>
            </div>
          </div>
          <div class="replacement-preview" :style="{ aspectRatio: String(previewAspectRatio), width: `min(100%, ${190 * previewAspectRatio}px)` }">
            <img :src="previewUrl ?? ''" alt="Replacement floor plan preview">
            <span v-for="pin in pins" :key="pin.id" class="preview-pin" :style="{ left: `${pin.x * 100}%`, top: `${pin.y * 100}%` }">{{ assetForPin(pin)?.asset_id ?? pin.asset_id }}</span>
          </div>
        </div>

        <div v-if="reviewPending" class="review-banner" role="status">
          <span><strong>Review saved pin positions</strong> · {{ pendingReviews }} remaining. Drag pins that moved on the new image.</span>
          <button type="button" class="locator-text-button" @click="markReviewDone">Finish review</button>
        </div>
        <div class="locator-toolbar">
          <span class="locator-floor-name">{{ currentFloor ? floorLabel(currentFloor) : 'Select a floor' }}</span>
          <div class="locator-tools">
            <label class="locator-button locator-secondary locator-upload" :class="{ disabled: !live || saving }">
              {{ floorplan ? 'Replace image' : 'Upload image' }}
              <input type="file" accept="image/*" :disabled="!live || saving" @change="chooseImage">
            </label>
            <button class="locator-icon-button" type="button" aria-label="Zoom out" :disabled="zoom <= 1" @click="setZoom(zoom - 0.25)">−</button>
            <span class="locator-zoom">{{ Math.round(zoom * 100) }}%</span>
            <button class="locator-icon-button" type="button" aria-label="Zoom in" :disabled="zoom >= 4" @click="setZoom(zoom + 0.25)">+</button>
            <button class="locator-button locator-secondary" type="button" @click="resetView">Reset view</button>
          </div>
        </div>

        <div v-if="loading" class="locator-empty">Loading floor plan…</div>
        <div v-else-if="!floorplan" class="locator-empty locator-empty-upload">
          <div class="empty-plan-mark" aria-hidden="true">⌖</div>
          <strong>No floor-plan image for this floor</strong>
          <span>Upload a JPG, PNG, or other supported image to start placing asset pins.</span>
        </div>
        <div
          v-else
          ref="stageRef"
          class="floorplan-stage"
          :class="{ placing: placementAssetId !== null, panning: isPanning }"
          :style="{ aspectRatio: String(stageAspectRatio) }"
          data-testid="floorplan-stage"
          @pointerdown="startPan"
          @pointermove="pan"
          @pointerup="endPan"
          @pointercancel="endPan"
          @click="placePin"
          @wheel.prevent="setZoom(zoom + ( $event.deltaY < 0 ? 0.1 : -0.1))"
        >
          <div class="floorplan-content" :style="{ transform: stageTransform }">
            <img class="floorplan-image" :src="floorplanImageUrl" :alt="`${currentFloor?.floor_label ?? 'Floor'} floor plan`" @load="setStageAspectRatio">
            <button
              v-for="pin in pins"
              :key="pin.id"
              type="button"
              class="floorplan-pin"
              :class="{ active: activePinId === pin.id, review: reviewPending && !reviewedPinIds.includes(pin.id) }"
              :style="{ left: `${(displayedPinPosition.get(pin.id)?.x ?? pin.x) * 100}%`, top: `${(displayedPinPosition.get(pin.id)?.y ?? pin.y) * 100}%` }"
              :aria-label="`Asset ${assetForPin(pin)?.name ?? pin.asset_id}, drag to move pin`"
              :data-asset-id="pin.asset_id"
              @pointerdown="startPinMove($event, pin)"
              @click.stop="selectPin(pin)"
            >
              <span class="pin-dot"></span>
              <span class="pin-label">{{ assetForPin(pin)?.asset_id ?? pin.asset_id }}</span>
            </button>
            <span v-if="placementAssetId !== null" class="placement-crosshair" aria-hidden="true">＋</span>
          </div>
          <div v-if="placementAssetId !== null" class="placement-instruction">Click the image to place {{ activeAsset?.name ?? placementAssetId }}</div>
        </div>
        <p v-if="floorplan" class="locator-help">Drag to pan · Scroll or use − / + to zoom · Drag a pin to move it</p>
      </section>

      <aside class="locator-sidebar">
        <div class="asset-search-block">
          <label for="locator-asset-search">Search equipment catalog</label>
          <input id="locator-asset-search" v-model="search" type="search" placeholder="Name, asset ID, type, or serial" autocomplete="off" :disabled="!live">
          <div class="locator-results" role="listbox" aria-label="Existing assets">
            <button
              v-for="asset in assetResults"
              :key="asset.asset_id"
              type="button"
              class="locator-result"
              :class="{ selected: selectedAssetId === asset.asset_id, pinned: pinByAsset.has(asset.asset_id) }"
              role="option"
              :aria-selected="selectedAssetId === asset.asset_id"
              :data-testid="`locator-asset-result-${asset.asset_id}`"
              @click="selectSearchResult(asset)"
            >
              <span class="result-copy"><strong>{{ asset.asset_id }} · {{ asset.name }}</strong><small>{{ asset.asset_type }} · {{ assetLocation(asset) }}</small></span>
              <span v-if="pinByAsset.has(asset.asset_id)" class="mapped-tag">Pinned</span>
              <span v-else class="result-arrow">↗</span>
            </button>
            <p v-if="searchingAssets" class="locator-no-results">Searching catalog…</p>
            <p v-else-if="!assetResults.length" class="locator-no-results">{{ search ? 'No assets match this search.' : 'Search by name, asset ID, type, or serial number.' }}</p>
          </div>
          <button
            v-if="activeAsset && floorplan && !pinByAsset.has(activeAsset.asset_id)"
            class="locator-button locator-primary locator-place-button"
            type="button"
            :disabled="!live || saving || (assetFloorId(activeAsset) !== null && assetFloorId(activeAsset) !== selectedFloorId)"
            @click="startPinPlacement(activeAsset)"
          >Place pin for {{ activeAsset.name }}</button>
          <p v-if="activeAsset && assetFloorId(activeAsset) !== null && assetFloorId(activeAsset) !== selectedFloorId" class="asset-floor-note">This asset is assigned to another floor. Selecting it will switch floors.</p>
        </div>

        <div class="locator-pin-list">
          <div class="pin-list-heading"><h3>Pinned assets</h3><span>{{ pins.length }}</span></div>
          <p v-if="!pins.length" class="pin-list-empty">No assets have a pin on this floor.</p>
          <button v-for="pin in pins" :key="pin.id" class="pin-list-row" :class="{ active: activePinId === pin.id }" type="button" @click="selectPin(pin); void focusPin(pin)">
            <span class="pin-list-icon">⌖</span>
            <span><strong>{{ assetForPin(pin)?.asset_id ?? pin.asset_id }}</strong><small>{{ assetForPin(pin)?.name ?? 'Asset record' }}</small></span>
            <span class="pin-row-arrow">›</span>
          </button>
        </div>

        <div v-if="activeAsset" class="selected-asset-card">
          <div class="selected-asset-copy"><span>Selected equipment</span><strong>{{ activeAsset.asset_id }} · {{ activeAsset.name }}</strong><small>{{ activeAsset.asset_type }}<template v-if="activeAsset.serial_number"> · SN {{ activeAsset.serial_number }}</template><br>{{ assetLocation(activeAsset) }}</small></div>
          <div class="selected-asset-actions">
            <a class="locator-button locator-secondary" :href="roomAuditApi.assetUrl(activeAsset.asset_id)" target="_blank" rel="noreferrer" data-testid="locator-asset-details">Open asset details</a>
            <button v-if="activePinId !== null" class="locator-danger-button" type="button" :disabled="saving" @click="removePin(pins.find((pin) => pin.id === activePinId)!)">Remove pin</button>
          </div>
        </div>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.floorplan-locator { padding: 20px; color: #18352f; }
.locator-header { display: flex; align-items: flex-end; justify-content: space-between; gap: 20px; margin-bottom: 17px; }
.locator-eyebrow { margin: 0 0 4px; color: #2e806d; font-size: 10px; font-weight: 800; letter-spacing: .11em; text-transform: uppercase; }
.locator-header h2 { margin: 0; font-family: 'DM Sans', sans-serif; font-size: 26px; letter-spacing: -.04em; }
.locator-description { margin: 6px 0 0; color: #71847e; font-size: 12px; }
.locator-floor-control { display: flex; flex-direction: column; gap: 5px; min-width: min(280px, 45%); color: #768680; font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: .08em; }
.locator-floor-control select, .asset-search-block input { height: 38px; border: 1px solid #d9e3df; border-radius: 8px; padding: 0 10px; background: #fff; color: #234039; font: inherit; letter-spacing: normal; text-transform: none; outline-color: #4a9a81; }
.locator-message { padding: 9px 12px; margin: 0 0 12px; border-radius: 7px; font-size: 12px; }
.locator-error { border: 1px solid #ecc8c2; background: #fff4f2; color: #9e3930; }
.locator-offline { border: 1px solid #ead9a4; background: #fff9e7; color: #785d19; }
.locator-layout { display: grid; grid-template-columns: minmax(0, 1.8fr) minmax(275px, .72fr); gap: 16px; align-items: start; }
.locator-map-column { min-width: 0; }
.locator-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-height: 42px; padding: 0 0 9px; }
.locator-floor-name { overflow: hidden; color: #627770; font-size: 11px; font-weight: 700; text-overflow: ellipsis; white-space: nowrap; }
.locator-tools, .replacement-actions { display: flex; align-items: center; gap: 6px; }
.locator-button, .locator-icon-button, .locator-text-button, .locator-danger-button { display: inline-flex; align-items: center; justify-content: center; min-height: 31px; border: 1px solid transparent; border-radius: 7px; padding: 0 10px; font: inherit; font-size: 10px; font-weight: 700; cursor: pointer; transition: background .16s, border-color .16s, color .16s; }
.locator-button:disabled, .locator-icon-button:disabled, .locator-danger-button:disabled { opacity: .48; cursor: default; }
.locator-primary { background: #276b59; color: white; }
.locator-primary:hover:not(:disabled) { background: #1d5849; }
.locator-secondary { border-color: #d9e3df; background: white; color: #49655c; }
.locator-secondary:hover:not(:disabled) { border-color: #95b3a8; background: #f7faf8; }
.locator-icon-button { width: 30px; min-height: 30px; padding: 0; border-color: #d9e3df; background: white; color: #426258; font-size: 16px; }
.locator-zoom { min-width: 37px; color: #74857f; font-size: 9px; font-variant-numeric: tabular-nums; text-align: center; }
.locator-upload { position: relative; overflow: hidden; }
.locator-upload input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.locator-upload.disabled { opacity: .48; }
.locator-empty { display: grid; min-height: 340px; place-content: center; justify-items: center; gap: 7px; border: 1px dashed #cbd9d3; border-radius: 9px; background: #f6f9f7; color: #72827c; text-align: center; font-size: 11px; }
.locator-empty strong { color: #415b52; font-size: 13px; }
.locator-empty span { max-width: 310px; }
.empty-plan-mark { display: grid; width: 42px; height: 42px; place-items: center; margin-bottom: 4px; border-radius: 50%; background: #e6f0eb; color: #43836d; font-size: 24px; }
.floorplan-stage { position: relative; overflow: hidden; width: 100%; aspect-ratio: 16 / 10; border: 1px solid #d8e3de; border-radius: 9px; background: #e8ede9; touch-action: none; user-select: none; }
.floorplan-stage.placing { cursor: crosshair; }
.floorplan-stage.panning { cursor: grabbing; }
.floorplan-content { position: absolute; inset: 0; transform-origin: 0 0; }
.floorplan-image { position: absolute; inset: 0; display: block; width: 100%; height: 100%; object-fit: fill; pointer-events: none; }
.floorplan-pin { position: absolute; z-index: 2; display: grid; justify-items: center; gap: 3px; min-width: 20px; padding: 0; border: 0; background: transparent; color: #173a30; cursor: grab; transform: translate(-50%, -50%); }
.floorplan-pin:active { cursor: grabbing; }
.pin-dot { width: 15px; height: 15px; border: 3px solid white; border-radius: 50%; background: #df684e; box-shadow: 0 1px 5px #1b342e88; }
.floorplan-pin.active .pin-dot { width: 20px; height: 20px; outline: 3px solid #df684e77; background: #236b58; }
.floorplan-pin.review .pin-dot { outline: 3px solid #f3b34799; }
.pin-label { max-width: 120px; overflow: hidden; border-radius: 4px; padding: 2px 4px; background: #183b32e8; color: white; font-size: 8px; font-weight: 800; text-overflow: ellipsis; white-space: nowrap; }
.placement-instruction { position: absolute; z-index: 5; inset: 10px 10px auto; width: max-content; max-width: calc(100% - 20px); margin: auto; border-radius: 5px; padding: 6px 10px; background: #1a493ddd; color: white; font-size: 10px; pointer-events: none; }
.placement-crosshair { position: absolute; inset: 50% auto auto 50%; color: #ce593f; font-size: 25px; pointer-events: none; transform: translate(-50%, -50%); }
.locator-help { margin: 6px 0 0; color: #8a9994; font-size: 9px; }
.locator-sidebar { display: flex; flex-direction: column; gap: 12px; }
.asset-search-block, .locator-pin-list, .selected-asset-card { border: 1px solid #e0e8e4; border-radius: 9px; background: #fff; }
.asset-search-block { padding: 12px; }
.asset-search-block > label { display: block; margin-bottom: 6px; color: #61766e; font-size: 9px; font-weight: 800; letter-spacing: .08em; text-transform: uppercase; }
.asset-search-block input { width: 100%; height: 34px; font-size: 10px; }
.locator-results { max-height: 245px; overflow: auto; margin-top: 7px; }
.locator-result { display: flex; align-items: center; gap: 7px; width: 100%; min-height: 45px; border: 0; border-bottom: 1px solid #eef2f0; padding: 6px 3px; background: transparent; color: inherit; text-align: left; cursor: pointer; }
.locator-result:hover, .locator-result.selected { background: #f2f8f5; }
.result-copy { display: flex; flex: 1; min-width: 0; flex-direction: column; gap: 3px; }
.result-copy strong { overflow: hidden; color: #34554a; font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
.result-copy small { overflow: hidden; color: #8a9993; font-size: 8px; text-overflow: ellipsis; white-space: nowrap; }
.mapped-tag { border-radius: 5px; padding: 3px 5px; background: #e4f2eb; color: #39735f; font-size: 8px; font-weight: 800; }
.result-arrow { color: #9badA5; font-size: 13px; }
.locator-no-results { margin: 11px 3px; color: #8a9993; font-size: 10px; }
.locator-place-button { width: 100%; margin-top: 8px; }
.asset-floor-note { margin: 8px 0 0; color: #899791; font-size: 9px; }
.locator-pin-list { overflow: hidden; }
.pin-list-heading { display: flex; align-items: center; justify-content: space-between; padding: 11px 12px 8px; }
.pin-list-heading h3 { margin: 0; color: #526b62; font-size: 10px; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; }
.pin-list-heading > span { display: grid; width: 19px; height: 19px; place-items: center; border-radius: 50%; background: #edf4f0; color: #4d7465; font-size: 9px; font-weight: 800; }
.pin-list-empty { margin: 0; padding: 2px 12px 13px; color: #8a9993; font-size: 9px; }
.pin-list-row { display: flex; align-items: center; gap: 8px; width: 100%; min-height: 46px; border: 0; border-top: 1px solid #eef2f0; padding: 6px 12px; background: white; color: inherit; text-align: left; cursor: pointer; }
.pin-list-row:hover, .pin-list-row.active { background: #f4f9f6; }
.pin-list-icon { display: grid; width: 25px; height: 25px; place-items: center; border-radius: 7px; background: #f8ece7; color: #bd654b; font-size: 14px; }
.pin-list-row > span:nth-child(2) { display: flex; flex: 1; min-width: 0; flex-direction: column; gap: 3px; }
.pin-list-row strong { overflow: hidden; color: #3a574d; font-size: 9px; text-overflow: ellipsis; white-space: nowrap; }
.pin-list-row small { overflow: hidden; color: #8a9993; font-size: 8px; text-overflow: ellipsis; white-space: nowrap; }
.pin-row-arrow { color: #90a29a; font-size: 16px; }
.selected-asset-card { padding: 11px; }
.selected-asset-copy { display: flex; flex-direction: column; gap: 4px; }
.selected-asset-copy span { color: #81928b; font-size: 8px; font-weight: 800; letter-spacing: .08em; text-transform: uppercase; }
.selected-asset-copy strong { color: #34564a; font-size: 10px; }
.selected-asset-copy small { color: #84938d; font-size: 8px; }
.selected-asset-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.locator-danger-button { border-color: #efd0ca; background: #fff8f6; color: #b34d3d; }
.locator-danger-button:hover:not(:disabled) { background: #ffefec; }
.review-banner { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 8px; border: 1px solid #efd59b; border-radius: 7px; padding: 8px 10px; background: #fff8e6; color: #705c2c; font-size: 9px; }
.review-banner strong { color: #584719; }
.locator-text-button { min-height: 25px; flex: 0 0 auto; border-color: #e6cf93; background: #fffdf7; color: #705719; }
.replacement-review { margin-bottom: 10px; border: 1px solid #d9e5df; border-radius: 9px; padding: 10px; background: #f7faf8; }
.replacement-copy { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 9px; }
.replacement-copy strong { color: #36564b; font-size: 10px; }
.replacement-copy p { max-width: 520px; margin: 4px 0 0; color: #788982; font-size: 9px; line-height: 1.45; }
.replacement-preview { position: relative; overflow: hidden; max-width: 100%; margin-inline: auto; border: 1px solid #d5dfda; border-radius: 6px; background: #e8ede9; }
.replacement-preview img { display: block; width: 100%; height: 100%; object-fit: fill; }
.preview-pin { position: absolute; border: 1px solid white; border-radius: 4px; padding: 2px 4px; background: #236b58e8; color: white; font-size: 7px; font-weight: 800; transform: translate(-50%, -50%); }
@media (max-width: 960px) { .locator-layout { grid-template-columns: 1fr; } .locator-sidebar { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); } .selected-asset-card { grid-column: 1 / -1; } }
@media (max-width: 640px) { .floorplan-locator { padding: 14px; } .locator-header { align-items: stretch; flex-direction: column; } .locator-floor-control { min-width: 0; } .locator-toolbar { align-items: flex-start; flex-direction: column; } .locator-tools { flex-wrap: wrap; } .locator-sidebar { display: flex; } .replacement-copy { align-items: flex-start; flex-direction: column; } .review-banner { align-items: flex-start; flex-direction: column; } }
</style>
