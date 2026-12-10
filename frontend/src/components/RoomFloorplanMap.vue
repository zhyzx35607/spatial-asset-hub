<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { roomAuditApi } from '../services/roomAuditApi'
import { floorplanMapApi } from '../services/floorplanMapApi'
import type { FloorplanMapAsset, FloorplanMapPin, RoomFloorplanMap } from '../services/floorplanMapApi'
import type { CatalogAsset } from '../types/roomAudit'
import type { Room } from '../types/spatial'

const props = defineProps<{
  live: boolean
  rooms: Room[]
  initialRoomId: number | null
  initialAssetId?: string | null
  canManage: boolean
}>()

const emit = defineEmits<{
  (event: 'select-room', roomId: number): void
}>()

type DisplayAsset = CatalogAsset | FloorplanMapAsset
type PointerPoint = { x: number; y: number }

const selectedRoomId = ref<number | null>(props.initialRoomId ?? props.rooms[0]?.id ?? null)
const floorplan = ref<RoomFloorplanMap | null>(null)
const allAssets = ref<CatalogAsset[]>([])
const searchResults = ref<CatalogAsset[]>([])
const search = ref('')
const selectedPinId = ref<number | null>(null)
const placementAssetId = ref<string | null>(props.initialAssetId ?? null)
const movingPinId = ref<number | null>(null)
const zoom = ref(1)
const panX = ref(0)
const panY = ref(0)
const imageAspectRatio = ref(1.6)
const imageVersion = ref(0)
const loading = ref(false)
const saving = ref(false)
const searching = ref(false)
const error = ref('')
const feedback = ref('')
const fileInput = ref<HTMLInputElement | null>(null)
const mapViewport = ref<HTMLElement | null>(null)
const activePointers = new Map<number, PointerPoint>()
const pinDrag = ref<{ pinId: number; start: PointerPoint; moved: boolean } | null>(null)
let loadSequence = 0
let searchSequence = 0
let searchTimer: ReturnType<typeof setTimeout> | null = null
let stagePointerStart: PointerPoint | null = null
let stagePanStart: { x: number; y: number; panX: number; panY: number } | null = null
let pinchStart: { distance: number; zoom: number; x: number; y: number; panX: number; panY: number } | null = null

const currentRoom = computed(() => props.rooms.find((room) => room.id === selectedRoomId.value) ?? null)
const pins = computed(() => floorplan.value?.pins ?? [])
const pinnedAssetIds = computed(() => new Set(pins.value.map((pin) => pin.asset_id)))
const displayedAssets = computed(() => search.value.trim() ? searchResults.value : allAssets.value)
const unmarkedAssets = computed(() => displayedAssets.value.filter((asset) => !pinnedAssetIds.value.has(asset.asset_id)))
const activePin = computed(() => pins.value.find((pin) => pin.id === selectedPinId.value) ?? null)
const activeAsset = computed(() => activePin.value?.asset ?? null)
const selectedPlacementAsset = computed(() => allAssets.value.find((asset) => asset.asset_id === placementAssetId.value) ?? null)
const imageUrl = computed(() => {
  if (!floorplan.value) return ''
  const separator = floorplan.value.image_url.includes('?') ? '&' : '?'
  return `${floorplan.value.image_url}${separator}v=${imageVersion.value}`
})
const placementHint = computed(() => {
  if (selectedPlacementAsset.value) return `点击平面图，为“${selectedPlacementAsset.value.name}”标记位置。`
  if (movingPinId.value !== null) return '点击平面图选择新的设备位置。'
  return '搜索设备后，可为未标记设备添加位置。'
})

watch(() => props.initialRoomId, (roomId) => {
  if (roomId !== null && roomId !== selectedRoomId.value) selectedRoomId.value = roomId
})

watch(() => props.initialAssetId, (assetId) => {
  if (assetId) {
    search.value = assetId
    placementAssetId.value = assetId
  }
})

watch(() => props.rooms, (rooms) => {
  if (!selectedRoomId.value || !rooms.some((room) => room.id === selectedRoomId.value)) {
    selectedRoomId.value = rooms[0]?.id ?? null
  }
}, { deep: true })

watch(selectedRoomId, (roomId) => {
  if (roomId !== null) emit('select-room', roomId)
  resetMapView()
  void loadRoom(roomId)
}, { immediate: true })

watch(() => props.live, () => void loadRoom(selectedRoomId.value), { immediate: true })

watch(search, (query) => {
  const sequence = ++searchSequence
  if (searchTimer) clearTimeout(searchTimer)
  if (!props.live || !selectedRoomId.value) {
    searchResults.value = []
    return
  }
  if (!query.trim()) {
    searchResults.value = allAssets.value
    searching.value = false
    return
  }
  searching.value = true
  searchTimer = setTimeout(async () => {
    try {
      const results = await roomAuditApi.searchAssets(query.trim(), false, selectedRoomId.value ?? undefined)
      if (sequence === searchSequence) {
        searchResults.value = results
        const match = results.find((asset) => asset.asset_id.toLocaleLowerCase() === query.trim().toLocaleLowerCase())
        if (match && pinnedAssetIds.value.has(match.asset_id)) {
          const pin = pins.value.find((item) => item.asset_id === match.asset_id)
          if (pin) selectedPinId.value = pin.id
        }
      }
    } catch (cause) {
      if (sequence === searchSequence) error.value = (cause as Error).message || '搜索空间设备失败。'
    } finally {
      if (sequence === searchSequence) searching.value = false
    }
  }, 180)
})

onBeforeUnmount(() => {
  if (searchTimer) clearTimeout(searchTimer)
})

async function loadRoom(roomId: number | null) {
  const sequence = ++loadSequence
  floorplan.value = null
  allAssets.value = []
  searchResults.value = []
  selectedPinId.value = null
  error.value = ''
  feedback.value = ''
  if (!roomId || !props.live) {
    loading.value = false
    return
  }
  loading.value = true
  try {
    const [mapResult, assetResult] = await Promise.all([
      floorplanMapApi.get(roomId),
      roomAuditApi.searchAssets('', false, roomId),
    ])
    if (sequence !== loadSequence) return
    floorplan.value = mapResult
    allAssets.value = assetResult
    searchResults.value = assetResult
    imageVersion.value += 1
    if (props.initialAssetId) {
      const pin = mapResult?.pins.find((item) => item.asset_id === props.initialAssetId)
      if (pin) selectedPinId.value = pin.id
    }
  } catch (cause) {
    if (sequence === loadSequence) error.value = (cause as Error).message || '加载空间平面图失败。'
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}

function resetMapView() {
  zoom.value = 1
  panX.value = 0
  panY.value = 0
}

function setZoom(nextZoom: number, centerX?: number, centerY?: number) {
  const boundedZoom = Math.max(0.7, Math.min(4, nextZoom))
  if (mapViewport.value && centerX !== undefined && centerY !== undefined) {
    const rect = mapViewport.value.getBoundingClientRect()
    const screenX = centerX - rect.left
    const screenY = centerY - rect.top
    const ratio = boundedZoom / zoom.value
    panX.value = screenX - (screenX - panX.value) * ratio
    panY.value = screenY - (screenY - panY.value) * ratio
  }
  zoom.value = boundedZoom
}

function changeZoom(direction: number) {
  const rect = mapViewport.value?.getBoundingClientRect()
  if (rect) setZoom(zoom.value + direction, rect.left + rect.width / 2, rect.top + rect.height / 2)
}

function imageLoaded(event: Event) {
  const image = event.target as HTMLImageElement
  if (image.naturalWidth && image.naturalHeight) imageAspectRatio.value = image.naturalWidth / image.naturalHeight
}

function pointOnMap(clientX: number, clientY: number): PointerPoint {
  const rect = mapViewport.value?.getBoundingClientRect()
  if (!rect) return { x: 0.5, y: 0.5 }
  const x = (clientX - rect.left - panX.value) / (zoom.value * rect.width)
  const y = (clientY - rect.top - panY.value) / (zoom.value * rect.height)
  return {
    x: Math.max(0, Math.min(1, x)),
    y: Math.max(0, Math.min(1, y)),
  }
}

function mapTransform() {
  return `translate(${panX.value}px, ${panY.value}px) scale(${zoom.value})`
}

function beginStagePointer(event: PointerEvent) {
  if (!imageUrl.value || (event.target instanceof Element && event.target.closest('.map-pin'))) return
  mapViewport.value?.setPointerCapture(event.pointerId)
  activePointers.set(event.pointerId, { x: event.clientX, y: event.clientY })
  if (activePointers.size === 1) {
    stagePointerStart = { x: event.clientX, y: event.clientY }
    stagePanStart = { x: event.clientX, y: event.clientY, panX: panX.value, panY: panY.value }
  } else if (activePointers.size === 2) {
    const [first, second] = [...activePointers.values()]
    const midpoint = { x: (first.x + second.x) / 2, y: (first.y + second.y) / 2 }
    pinchStart = {
      distance: Math.hypot(second.x - first.x, second.y - first.y),
      zoom: zoom.value,
      x: midpoint.x,
      y: midpoint.y,
      panX: panX.value,
      panY: panY.value,
    }
    stagePointerStart = null
  }
}

function moveStagePointer(event: PointerEvent) {
  if (!activePointers.has(event.pointerId)) return
  activePointers.set(event.pointerId, { x: event.clientX, y: event.clientY })
  if (activePointers.size >= 2 && pinchStart) {
    const [first, second] = [...activePointers.values()]
    const distance = Math.hypot(second.x - first.x, second.y - first.y)
    const midpointX = (first.x + second.x) / 2
    const midpointY = (first.y + second.y) / 2
    const nextZoom = Math.max(0.7, Math.min(4, pinchStart.zoom * distance / Math.max(1, pinchStart.distance)))
    const rect = mapViewport.value?.getBoundingClientRect()
    if (rect) {
      const ratio = nextZoom / pinchStart.zoom
      const baseX = pinchStart.x - rect.left
      const baseY = pinchStart.y - rect.top
      panX.value = midpointX - rect.left - (baseX - pinchStart.panX) * ratio
      panY.value = midpointY - rect.top - (baseY - pinchStart.panY) * ratio
      zoom.value = nextZoom
    }
    return
  }
  if (activePointers.size === 1 && stagePanStart && zoom.value > 1 && stagePointerStart) {
    panX.value = stagePanStart.panX + event.clientX - stagePanStart.x
    panY.value = stagePanStart.panY + event.clientY - stagePanStart.y
  }
}

function finishStagePointer(event: PointerEvent) {
  const pointer = activePointers.get(event.pointerId)
  const wasSinglePointer = activePointers.size === 1
  const tap = wasSinglePointer && pointer && stagePointerStart
    && Math.hypot(event.clientX - stagePointerStart.x, event.clientY - stagePointerStart.y) < 8
  if (tap && (placementAssetId.value || movingPinId.value !== null)) {
    void saveAtPoint(pointOnMap(event.clientX, event.clientY))
  }
  activePointers.delete(event.pointerId)
  if (activePointers.size < 2) pinchStart = null
  stagePointerStart = activePointers.size === 0 ? null : stagePointerStart
  stagePanStart = activePointers.size === 0 ? null : stagePanStart
}

function wheelZoom(event: WheelEvent) {
  event.preventDefault()
  setZoom(zoom.value + (event.deltaY < 0 ? 0.12 : -0.12), event.clientX, event.clientY)
}

async function chooseImage(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !selectedRoomId.value) return
  if (!['image/png', 'image/jpeg'].includes(file.type)) {
    error.value = '请选择 PNG 或 JPEG 平面图。'
    return
  }
  saving.value = true
  error.value = ''
  try {
    floorplan.value = await floorplanMapApi.upload(selectedRoomId.value, file)
    imageVersion.value += 1
    feedback.value = '平面图已保存。'
    resetMapView()
  } catch (cause) {
    error.value = (cause as Error).message || '保存平面图失败。'
  } finally {
    saving.value = false
  }
}

function startPlacing(asset: CatalogAsset) {
  placementAssetId.value = asset.asset_id
  movingPinId.value = null
  selectedPinId.value = null
  feedback.value = `点击平面图，为“${asset.name}”标记位置。`
}

function startMoving(pin: FloorplanMapPin) {
  movingPinId.value = pin.id
  placementAssetId.value = null
  selectedPinId.value = pin.id
  feedback.value = `点击平面图，为“${pin.asset.name}”选择新位置。`
}

function selectPin(pin: FloorplanMapPin) {
  selectedPinId.value = pin.id
  placementAssetId.value = null
  movingPinId.value = null
}

async function saveAtPoint(point: PointerPoint) {
  if (!selectedRoomId.value || !floorplan.value || !props.canManage || saving.value) return
  saving.value = true
  error.value = ''
  try {
    if (placementAssetId.value) {
      const addedPin = await floorplanMapApi.addPin(selectedRoomId.value, {
        asset_id: placementAssetId.value,
        x: point.x,
        y: point.y,
      })
      floorplan.value.pins = [...floorplan.value.pins, addedPin]
      selectedPinId.value = addedPin.id
      placementAssetId.value = null
      feedback.value = `${addedPin.asset.name}的位置已保存。`
    } else if (movingPinId.value !== null) {
      const pin = pins.value.find((item) => item.id === movingPinId.value)
      if (!pin) return
      const movedPin = await floorplanMapApi.movePin(pin.id, { x: point.x, y: point.y })
      updatePin(movedPin)
      selectedPinId.value = movedPin.id
      movingPinId.value = null
      feedback.value = `${movedPin.asset.name}的位置已更新。`
    }
  } catch (cause) {
    error.value = (cause as Error).message || '保存设备位置失败。'
  } finally {
    saving.value = false
  }
}

function updatePin(updated: FloorplanMapPin) {
  if (!floorplan.value) return
  floorplan.value.pins = floorplan.value.pins.map((pin) => pin.id === updated.id ? updated : pin)
}

function beginPinDrag(event: PointerEvent, pin: FloorplanMapPin) {
  if (!props.canManage || event.button !== 0) return
  event.preventDefault()
  event.stopPropagation()
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  pinDrag.value = {
    pinId: pin.id,
    start: { x: event.clientX, y: event.clientY },
    moved: false,
  }
  selectedPinId.value = pin.id
}

function movePinDrag(event: PointerEvent) {
  const drag = pinDrag.value
  if (!drag || !floorplan.value) return
  const distance = Math.hypot(event.clientX - drag.start.x, event.clientY - drag.start.y)
  if (distance < 5) return
  drag.moved = true
  const position = pointOnMap(event.clientX, event.clientY)
  floorplan.value.pins = floorplan.value.pins.map((pin) => pin.id === drag.pinId
    ? { ...pin, x: position.x, y: position.y }
    : pin)
}

async function finishPinDrag() {
  const drag = pinDrag.value
  pinDrag.value = null
  if (!drag?.moved || !floorplan.value) return
  const pin = pins.value.find((item) => item.id === drag.pinId)
  if (!pin) return
  try {
    saving.value = true
    const savedPin = await floorplanMapApi.movePin(pin.id, { x: pin.x, y: pin.y })
    updatePin(savedPin)
    feedback.value = `${savedPin.asset.name}的位置已更新。`
  } catch (cause) {
    error.value = (cause as Error).message || '移动设备标记失败。'
    await loadRoom(selectedRoomId.value)
  } finally {
    saving.value = false
  }
}

async function removeSelectedPin() {
  if (!activePin.value || !floorplan.value) return
  const removedPin = activePin.value
  saving.value = true
  error.value = ''
  try {
    await floorplanMapApi.removePin(removedPin.id)
    floorplan.value.pins = floorplan.value.pins.filter((pin) => pin.id !== removedPin.id)
    selectedPinId.value = null
    feedback.value = `${removedPin.asset.name}的位置标记已移除。`
  } catch (cause) {
    error.value = (cause as Error).message || '移除设备标记失败。'
  } finally {
    saving.value = false
  }
}

function assetStatus(asset: DisplayAsset): string {
  if ('condition_status' in asset && asset.condition_status) return asset.condition_status
  if ('due_status' in asset && asset.due_status === 'overdue') return '借用逾期'
  if ('due_status' in asset && asset.due_status === 'upcoming') return '即将到期'
  if ('availability' in asset && asset.availability === 'checked_out') return '借用中'
  if ('availability' in asset && asset.availability === 'overdue') return '借用逾期'
  if ('availability' in asset && asset.availability === 'upcoming') return '即将到期'
  if ('current_loan_id' in asset && asset.current_loan_id) return '借用中'
  return '正常'
}

function borrowerLabel(asset: DisplayAsset): string | null {
  if ('borrower' in asset && asset.borrower) return asset.borrower
  if ('current_holder' in asset && asset.current_holder) return asset.current_holder
  return null
}

function dueDateLabel(asset: DisplayAsset): string | null {
  if ('due_date' in asset && asset.due_date) return asset.due_date.replace('T', ' ').slice(0, 16)
  if ('checkout_due_date' in asset && asset.checkout_due_date) return asset.checkout_due_date.replace('T', ' ').slice(0, 16)
  return null
}

function detailUrl(asset: FloorplanMapAsset): string {
  return asset.asset_url || roomAuditApi.assetUrl(asset.asset_id)
}
</script>

<template>
  <section class="panel room-floorplan-map" data-testid="room-floorplan-map">
    <header class="map-header">
      <div>
        <h2>空间设备平面图</h2>
        <p>按空间查看设备位置，搜索后可直接打开设备详情。</p>
      </div>
      <label class="room-picker">
        <span>当前空间</span>
        <select v-model.number="selectedRoomId" class="input-select" data-testid="floorplan-room-picker">
          <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.room_code }} · {{ room.room_name }}</option>
        </select>
      </label>
    </header>

    <p v-if="!live" class="map-message">连接资产服务后可查看和维护空间设备位置。</p>
    <template v-else>
      <div class="map-toolbar">
        <label class="map-search">
          <span class="sr-only">搜索当前空间设备</span>
          <input v-model="search" class="input-text" type="search" placeholder="搜索设备名称、编号或序列号" data-testid="floorplan-map-search">
        </label>
        <span class="map-count">{{ pins.length }} 台已标记 · {{ allAssets.length - pins.length }} 台未标记</span>
        <div class="zoom-controls" aria-label="平面图缩放">
          <button class="btn btn-outline" type="button" aria-label="缩小平面图" :disabled="zoom <= 0.7" @click="changeZoom(-0.25)">−</button>
          <span>{{ Math.round(zoom * 100) }}%</span>
          <button class="btn btn-outline" type="button" aria-label="放大平面图" :disabled="zoom >= 4" @click="changeZoom(0.25)">＋</button>
          <button class="btn btn-outline reset-zoom" type="button" @click="resetMapView">重置</button>
        </div>
      </div>

      <p v-if="error" class="map-error" role="alert">{{ error }}</p>
      <p v-else-if="feedback" class="map-feedback" role="status">{{ feedback }}</p>
      <p v-if="placementAssetId || movingPinId !== null" class="placement-hint">{{ placementHint }}</p>

      <div class="map-layout">
        <div class="map-main">
          <div
            ref="mapViewport"
            class="map-viewport"
            :class="{ 'is-interactive': imageUrl, 'is-saving': saving }"
            :style="{ aspectRatio: String(imageAspectRatio) }"
            data-testid="floorplan-map-viewport"
            @pointerdown="beginStagePointer"
            @pointermove="moveStagePointer"
            @pointerup="finishStagePointer"
            @pointercancel="finishStagePointer"
            @wheel="wheelZoom"
          >
            <div v-if="imageUrl" class="map-stage" :style="{ transform: mapTransform() }">
              <img :src="imageUrl" :alt="`${currentRoom?.room_name ?? '空间'}平面图`" draggable="false" @load="imageLoaded">
              <button
                v-for="pin in pins"
                :key="pin.id"
                class="map-pin"
                :class="{ 'is-selected': selectedPinId === pin.id, 'is-search-match': search && searchResults.some((asset) => asset.asset_id === pin.asset_id) }"
                :style="{ left: `${pin.x * 100}%`, top: `${pin.y * 100}%` }"
                type="button"
                :aria-label="`${pin.asset.name}，${assetStatus(pin.asset)}，点击查看设备信息`"
                :title="`${pin.asset.name} · ${assetStatus(pin.asset)}`"
                data-testid="floorplan-map-pin"
                @pointerdown="beginPinDrag($event, pin)"
                @pointermove="movePinDrag"
                @pointerup="finishPinDrag"
                @pointercancel="finishPinDrag"
                @click.stop="selectPin(pin)"
              >
                <span class="pin-dot"></span>
                <span class="pin-label">{{ pin.asset.name }}</span>
              </button>
            </div>
            <div v-else class="map-empty">
              <strong>{{ loading ? '正在加载空间平面图…' : '此空间还没有平面图' }}</strong>
              <span v-if="canManage">上传 PNG 或 JPEG 图片后即可标注设备位置。</span>
              <span v-else>请联系管理员上传空间平面图。</span>
            </div>
          </div>
          <div class="map-image-footer">
            <span>{{ floorplan?.image_name || '尚未上传图片' }}</span>
            <label v-if="canManage" class="btn btn-outline image-upload-button" :class="{ disabled: saving }">
              {{ floorplan ? '替换平面图' : '上传平面图' }}
              <input ref="fileInput" type="file" accept="image/png,image/jpeg" :disabled="saving" data-testid="floorplan-map-upload" @change="chooseImage">
            </label>
          </div>
          <p class="map-instructions">{{ canManage ? '拖动标记可调整位置。手机上可双指缩放，放大后单指拖动平移。' : '手机上可双指缩放，放大后单指拖动平移。' }}</p>
        </div>

        <aside class="asset-sidebar">
          <section v-if="activePin" class="asset-detail-card" data-testid="floorplan-map-asset-detail">
            <div class="detail-heading">
              <div>
                <span class="asset-status">{{ assetStatus(activePin.asset) }}</span>
                <h3>{{ activePin.asset.name }}</h3>
              </div>
              <button type="button" class="btn-icon" aria-label="关闭设备信息" @click="selectedPinId = null">×</button>
            </div>
            <dl>
              <div><dt>设备编号</dt><dd>{{ activePin.asset.asset_id }}</dd></div>
              <div><dt>设备类型</dt><dd>{{ activePin.asset.asset_type }}</dd></div>
              <div v-if="activePin.asset.serial_number"><dt>序列号</dt><dd>{{ activePin.asset.serial_number }}</dd></div>
              <div v-if="borrowerLabel(activePin.asset)"><dt>借用人</dt><dd>{{ borrowerLabel(activePin.asset) }}</dd></div>
              <div v-if="dueDateLabel(activePin.asset)"><dt>应还时间</dt><dd>{{ dueDateLabel(activePin.asset) }}</dd></div>
            </dl>
            <a class="btn btn-primary detail-link" :href="detailUrl(activePin.asset)" target="_blank" rel="noreferrer">打开设备详情</a>
            <div v-if="canManage" class="pin-actions">
              <button class="btn btn-outline" type="button" :disabled="saving" @click="startMoving(activePin)">移动标记</button>
              <button class="btn btn-outline remove-pin" type="button" :disabled="saving" @click="removeSelectedPin">移除标记</button>
            </div>
          </section>

          <section class="unmarked-section">
            <header>
              <h3>未标记设备</h3>
              <span>{{ unmarkedAssets.length }}</span>
            </header>
            <p v-if="searching" class="sidebar-note">正在搜索…</p>
            <p v-else-if="!unmarkedAssets.length" class="sidebar-note">{{ search ? '没有匹配的未标记设备。' : '本空间设备均已标记。' }}</p>
            <ul v-else>
              <li v-for="asset in unmarkedAssets" :key="asset.asset_id">
                <button class="asset-choice" type="button" :disabled="!floorplan || !canManage || saving" @click="startPlacing(asset)">
                  <span><strong>{{ asset.name }}</strong><small>{{ asset.asset_id }} · {{ assetStatus(asset) }}</small></span>
                  <span v-if="canManage" class="place-label">标记</span>
                </button>
              </li>
            </ul>
          </section>
        </aside>
      </div>
    </template>
  </section>
</template>

<style scoped>
.room-floorplan-map { display: grid; gap: 16px; }
.map-header, .map-toolbar, .map-image-footer, .detail-heading, .unmarked-section > header { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.map-header h2, .asset-detail-card h3, .unmarked-section h3 { margin: 0; }
.map-header p, .map-instructions, .sidebar-note { margin: 5px 0 0; color: var(--text-muted, #768394); font-size: 13px; }
.room-picker { display: grid; gap: 5px; width: min(360px, 100%); color: var(--text-muted, #768394); font-size: 12px; }
.map-toolbar { flex-wrap: wrap; }
.map-search { flex: 1 1 260px; }
.map-count { color: var(--text-muted, #768394); font-size: 13px; white-space: nowrap; }
.zoom-controls { display: flex; align-items: center; gap: 7px; }
.zoom-controls .btn { min-width: 40px; min-height: 38px; padding: 6px 10px; }
.zoom-controls span { min-width: 48px; text-align: center; color: var(--text-muted, #768394); font-size: 13px; }
.reset-zoom { min-width: auto !important; }
.map-layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(250px, 300px); align-items: start; gap: 16px; }
.map-main { min-width: 0; }
.map-viewport { position: relative; width: 100%; overflow: hidden; border: 1px solid var(--border-color, #dce3ec); border-radius: 12px; background: #edf2f7; touch-action: none; }
.map-viewport.is-interactive { cursor: crosshair; }
.map-viewport.is-saving { cursor: progress; }
.map-stage { position: absolute; inset: 0; transform-origin: top left; user-select: none; }
.map-stage > img { display: block; width: 100%; height: 100%; object-fit: fill; pointer-events: none; user-select: none; }
.map-pin { position: absolute; z-index: 1; display: grid; justify-items: center; gap: 3px; max-width: 150px; padding: 2px 4px; border: 0; background: transparent; color: #14253a; cursor: grab; touch-action: none; transform: translate(-50%, -50%); }
.map-pin:active { cursor: grabbing; }
.pin-dot { width: 20px; height: 20px; border: 3px solid #fff; border-radius: 50%; background: #d4443e; box-shadow: 0 2px 8px #14253a66; }
.pin-label { max-width: 145px; overflow: hidden; padding: 2px 6px; border-radius: 5px; background: #fff; box-shadow: 0 1px 5px #14253a33; font-size: 11px; line-height: 1.3; text-overflow: ellipsis; white-space: nowrap; }
.map-pin.is-selected .pin-dot, .map-pin.is-search-match .pin-dot { width: 26px; height: 26px; border-color: #ffe592; background: #0d6ec5; box-shadow: 0 0 0 4px #0d6ec555; }
.map-empty { position: absolute; inset: 0; display: grid; place-content: center; justify-items: center; gap: 9px; padding: 20px; color: #526176; text-align: center; }
.map-empty strong { color: #26384e; }
.map-empty span { font-size: 13px; }
.map-image-footer { min-height: 48px; color: var(--text-muted, #768394); font-size: 12px; }
.image-upload-button { position: relative; overflow: hidden; }
.image-upload-button input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.image-upload-button.disabled { pointer-events: none; opacity: .6; }
.asset-sidebar { display: grid; gap: 14px; min-width: 0; }
.asset-detail-card, .unmarked-section { padding: 14px; border: 1px solid var(--border-color, #dce3ec); border-radius: 10px; background: var(--surface, #fff); }
.asset-detail-card h3 { margin-top: 5px; font-size: 16px; }
.asset-status { color: #526176; font-size: 12px; }
.asset-detail-card dl { display: grid; gap: 9px; margin: 16px 0; }
.asset-detail-card dl div { display: grid; grid-template-columns: 70px minmax(0, 1fr); gap: 8px; font-size: 12px; }
.asset-detail-card dt { color: var(--text-muted, #768394); }
.asset-detail-card dd { margin: 0; overflow-wrap: anywhere; color: #26384e; }
.detail-link { display: flex; justify-content: center; text-decoration: none; }
.pin-actions { display: flex; gap: 8px; margin-top: 10px; }
.pin-actions .btn { flex: 1; min-height: 38px; padding: 6px 8px; font-size: 12px; }
.remove-pin { color: #a52e31; }
.unmarked-section > header { margin-bottom: 8px; }
.unmarked-section h3 { font-size: 14px; }
.unmarked-section > header > span { display: grid; min-width: 24px; height: 24px; place-items: center; border-radius: 12px; background: #edf2f7; color: #526176; font-size: 12px; }
.unmarked-section ul { display: grid; gap: 5px; max-height: 340px; margin: 0; padding: 0; overflow: auto; list-style: none; }
.asset-choice { display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 100%; padding: 8px 6px; border: 0; border-radius: 7px; background: transparent; color: inherit; text-align: left; cursor: pointer; }
.asset-choice:hover:not(:disabled), .asset-choice:focus-visible { background: #f0f5fb; }
.asset-choice:disabled { cursor: not-allowed; opacity: .65; }
.asset-choice > span:first-child { display: grid; gap: 3px; min-width: 0; }
.asset-choice strong { overflow: hidden; font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }
.asset-choice small { color: var(--text-muted, #768394); font-size: 11px; }
.place-label { color: #176baf; font-size: 12px; white-space: nowrap; }
.map-error, .map-message { margin: 0; padding: 10px 12px; border-radius: 8px; background: #fff0f0; color: #9a2e30; font-size: 13px; }
.map-feedback, .placement-hint { margin: 0; color: #176baf; font-size: 13px; }
.map-instructions { margin-top: 7px; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }

@media (max-width: 760px) {
  .map-header { align-items: stretch; flex-direction: column; }
  .room-picker { width: 100%; }
  .map-toolbar { align-items: stretch; }
  .map-search { flex-basis: 100%; }
  .map-count { align-self: center; }
  .zoom-controls { justify-content: flex-end; }
  .map-layout { grid-template-columns: minmax(0, 1fr); }
  .asset-sidebar { grid-row: 2; }
  .unmarked-section ul { max-height: 250px; }
  .map-image-footer { align-items: flex-start; flex-direction: column; padding-top: 10px; }
}
</style>
