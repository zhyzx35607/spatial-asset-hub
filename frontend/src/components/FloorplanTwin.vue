<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { compareDrawings, type DrawingDiff } from '../utils/dxfDiff'
import { requestJson } from '../services/api'
import { DEMO_SAMPLE_DXF } from '../data/demoFallback'
import type {
  Building,
  ColorMode,
  Department,
  DepartmentQuotaItem,
  DxfParseResult,
  Floor,
  Room,
} from '../types/spatial'
import { getLegendForMode, resolveRoomColors } from '../utils/spatialColors'

const props = defineProps<{
  live?: boolean
  buildings: Building[]
  floors: Floor[]
  rooms: Room[]
  departments: Department[]
  quotaByDeptId: Map<number, DepartmentQuotaItem>
  selectedBuildingId: number
  selectedFloorId: number
  selectedRoomId: number | null
  colorMode: ColorMode
  dxfPreview: DxfParseResult | null
}>()

const emit = defineEmits<{
  (e: 'select-building', buildingId: number): void
  (e: 'select-floor', floorId: number): void
  (e: 'select-room', room: Room): void
  (e: 'change-color-mode', mode: ColorMode): void
  (e: 'parse-dxf-text', dxfText: string, fileName: string): void
  (e: 'import-dxf-floor', dxfText: string, fileName: string): void
  (e: 'clear-dxf-preview'): void
  (e: 'allocate', ids: number[], department: number | null): void
}>()


const hoveredRoom = ref<Room | null>(null)
const projection = ref<'2d' | '2.5d'>('2d')
const zoom = ref(1)
const panX = ref(0)
const panY = ref(0)
const dragStart = ref<{ x: number; y: number } | null>(null)
const dragEnd = ref<{ x: number; y: number } | null>(null)
const dragOrigin = ref({ x: 0, y: 0 })
const selecting = ref(false)
const boxOrigin = ref({ x: 0, y: 0 })
const selectedIds = ref<number[]>([])
const target = ref<number | null>(null)
const revisionMode = ref(false)
const revisions = ref(['', ''])
const diff = ref<DrawingDiff | null>(null)
const diffError = ref('')
const comparing = ref(false)
watch(() => props.selectedFloorId, () => { selectedIds.value = []; panX.value = 0; panY.value = 0; zoom.value = 1 })
const selection = computed(() => {
  const a = dragStart.value, b = dragEnd.value
  return selecting.value && a && b ? {
    x: Math.min(a.x, b.x), y: Math.min(a.y, b.y),
    width: Math.abs(a.x - b.x), height: Math.abs(a.y - b.y),
  } : null
})
function cursor(event: PointerEvent) {
  const svg = event.currentTarget as SVGSVGElement
  const matrix = svg.getScreenCTM()
  if (!matrix) return { x: event.clientX, y: event.clientY }
  const point = svg.createSVGPoint()
  point.x = event.clientX
  point.y = event.clientY
  return point.matrixTransform(matrix.inverse())
}
function beginPan(event: PointerEvent) {
  if (event.button !== 0) return
  const point = cursor(event)
  if (selecting.value) {
    const rect = (event.currentTarget as SVGSVGElement).getBoundingClientRect()
    const view = currentFloor.value?.svg_view_box.split(' ').map(Number) ?? [0, 0, 1000, 540]
    boxOrigin.value = { x: rect.width / view[2], y: rect.height / view[3] }
    dragStart.value = { x: point.x / boxOrigin.value.x, y: point.y / boxOrigin.value.y }
  } else {
    dragStart.value = point
  }
  dragEnd.value = selecting.value ? dragStart.value : null
  if (!selecting.value) selectedIds.value = []
  dragOrigin.value = { x: panX.value, y: panY.value }
  if (selecting.value) (event.currentTarget as SVGSVGElement).setPointerCapture(event.pointerId)
}
function movePan(event: PointerEvent) {
  if (!dragStart.value) return
  const point = cursor(event)
  const dx = point.x - (selecting.value ? dragStart.value.x * boxOrigin.value.x : dragStart.value.x)
  const dy = point.y - (selecting.value ? dragStart.value.y * boxOrigin.value.y : dragStart.value.y)
  if (!selecting.value && !dragEnd.value) {
    if (Math.hypot(dx, dy) < 3 || event.type !== 'pointermove') return
    // Capture after movement so a stationary click still targets the room.
    ;(event.currentTarget as SVGSVGElement).setPointerCapture(event.pointerId)
  }
  dragEnd.value = selecting.value ? { x: point.x / boxOrigin.value.x, y: point.y / boxOrigin.value.y } : point
  if (!selecting.value) {
    panX.value = dragOrigin.value.x + dx
    panY.value = dragOrigin.value.y + dy
  }
}
function endPan(event: PointerEvent) {
  movePan(event)
  const box = selection.value
  if (box && (box.width > 2 || box.height > 2)) selectedIds.value = floorRooms.value.filter((room) => {
    const x = (room.centroid_x - 500) * zoom.value + 500 + panX.value
    const y = (room.centroid_y - 270) * zoom.value + 270 + panY.value
    const scale = 920 / 48
    const first = room.polygon_json[0], opposite = room.polygon_json[2]
    const roomWidth = Math.abs(opposite.x - first.x) * scale
    const roomHeight = Math.abs(opposite.y - first.y) * scale
    return x + roomWidth / 2 >= box.x && x - roomWidth / 2 <= box.x + box.width &&
      y + roomHeight / 2 >= box.y && y - roomHeight / 2 <= box.y + box.height
  }).map((room) => room.id)
  dragStart.value = null
  dragEnd.value = null
}
async function setRevision(event: Event, index: number) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (file) revisions.value[index] = await file.text()
}
async function compareRevisions() {
  comparing.value = true
  diffError.value = ''
  try {
    const [old_dxf, new_dxf] = revisions.value
    diff.value = props.live ? await requestJson('/api/dxf/diff', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ old_dxf, new_dxf }),
    }) : compareDrawings(old_dxf, new_dxf)
  } catch (error) {
    diff.value = null
    diffError.value = (error as Error).message
  } finally { comparing.value = false }
}
const changeNames: Record<string, string> = {
  added: '新增', removed: '拆除', area_changed: '面积变更', label_changed: '标签变更',
  merged: '合并', split: '拆分', redesigned: '重新划分', geometry_changed: '边界变更',
}
function zoomMap(event: WheelEvent) {
  zoom.value = Math.min(4, Math.max(0.5, zoom.value * (event.deltaY < 0 ? 1.12 : 0.89)))
}

const showDxfPanel = ref(false)
const uploadedFileName = ref('nebula_custom_4f.dxf')
const dxfRawInput = ref(DEMO_SAMPLE_DXF)

const buildingFloors = computed(() =>
  props.floors.filter((f) => f.building_id === props.selectedBuildingId),
)

const currentFloor = computed(() =>
  props.floors.find((f) => f.id === props.selectedFloorId) ?? buildingFloors.value[0],
)

const floorRooms = computed(() =>
  props.rooms.filter((r) => r.floor_id === props.selectedFloorId),
)

const legendItems = computed(() => getLegendForMode(props.colorMode, props.departments))

const colorModes: Array<{ key: ColorMode; label: string }> = [
  { key: 'status', label: '使用状态' },
  { key: 'department', label: '所属部门' },
  { key: 'quota_heat', label: '超标热力' },
  { key: 'ownership', label: '权属类型' },
]

function getStyle(room: Room) {
  return resolveRoomColors(room, props.colorMode, props.quotaByDeptId)
}

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  uploadedFileName.value = file.name
  const reader = new FileReader()
  reader.onload = () => {
    const content = String(reader.result ?? '')
    dxfRawInput.value = content
    emit('parse-dxf-text', content, file.name)
  }
  reader.readAsText(file, 'utf-8')
}

function triggerPreview() {
  emit('parse-dxf-text', dxfRawInput.value, uploadedFileName.value)
}

function triggerImportToFloor() {
  emit('import-dxf-floor', dxfRawInput.value, uploadedFileName.value)
}
</script>

<template>
  <section class="panel twin-panel">
    <div class="twin-toolbar">
      <div class="selector-group">
        <div class="seg-group" role="tablist" aria-label="楼栋切换">
          <button
            v-for="b in buildings"
            :key="b.id"
            type="button"
            class="seg-btn"
            :class="{ active: b.id === selectedBuildingId }"
            @click="emit('select-building', b.id)"
          >
            {{ b.name }}
          </button>
        </div>

        <div class="seg-group floor-seg" role="tablist" aria-label="楼层切换">
          <button
            v-for="f in buildingFloors"
            :key="f.id"
            type="button"
            class="seg-btn"
            :class="{ active: f.id === selectedFloorId }"
            @click="emit('select-floor', f.id)"
          >
            {{ f.floor_number }}F
          </button>
        </div>
      </div>

      <div class="selector-group">
        <span class="toolbar-label">图层着色：</span>
        <div class="seg-group" role="group" aria-label="四维着色切换">
          <button
            v-for="cm in colorModes"
            :key="cm.key"
            type="button"
            class="seg-btn mode-btn"
            :data-mode="cm.key"
            :class="{ active: colorMode === cm.key }"
            @click="emit('change-color-mode', cm.key)"
          >
            {{ cm.label }}
          </button>
        </div>

        <button type="button" class="btn btn-outline" @click="revisionMode = !revisionMode">{{ revisionMode ? '返回平面' : '版本对比' }}</button>
        <button
          type="button"
          class="btn btn-outline"
          @click="showDxfPanel = !showDxfPanel"
        >
          {{ showDxfPanel ? '收起 CAD 解析器' : '上传/解析 DXF 图纸' }}
        </button>
      </div>
    </div>

    <div v-if="showDxfPanel" class="dxf-workbench">
      <div class="dxf-workbench-header">
        <div>
          <strong>CAD / ASCII DXF 空间几何实时解析引擎</strong>
          <p class="muted-text">
            支持解析 AutoCAD 标准 <code>LWPOLYLINE / POLYLINE</code> 闭合房间多边形，自动运行鞋带公式计算面积并匹配 <code>TEXT / MTEXT</code> 房间标签。
          </p>
        </div>
        <div class="dxf-actions">
          <label class="btn btn-secondary file-label">
            选择本地 .dxf 文件
            <input type="file" accept=".dxf,.txt" hidden @change="onFileChange" />
          </label>
          <button type="button" class="btn btn-primary" @click="triggerPreview">
            实时解析预览
          </button>
          <button
            v-if="dxfPreview"
            type="button"
            class="btn btn-accent"
            @click="triggerImportToFloor"
          >
            导入至当前楼层台账
          </button>
          <button
            v-if="dxfPreview"
            type="button"
            class="btn btn-outline"
            @click="emit('clear-dxf-preview')"
          >
            退出预览
          </button>
        </div>
      </div>

      <textarea
        v-model="dxfRawInput"
        class="dxf-textarea"
        rows="5"
        spellcheck="false"
        aria-label="ASCII DXF 内容输入"
      />

      <div v-if="dxfPreview" class="dxf-preview-summary">
        <span>解析房间数：<strong>{{ dxfPreview.rooms.length }}</strong> 间</span>
        <span>总建筑面积：<strong>{{ dxfPreview.total_gross_area_sqm }} ㎡</strong></span>
        <span>总使用面积：<strong>{{ dxfPreview.total_usable_area_sqm }} ㎡</strong></span>
        <span>坐标系范围：<code>{{ dxfPreview.view_box }}</code></span>
      </div>
    </div>

    <div class="floor-meta-bar" v-if="currentFloor">
      <div>
        <span class="floor-badge">{{ currentFloor.building_code }} · {{ currentFloor.floor_number }}F</span>
        <strong>{{ currentFloor.floor_label }}</strong>
        <span class="muted-text">
          （标高 {{ currentFloor.elevation_m }}m · 图源 {{ currentFloor.dxf_source_name || 'CAD-DXF' }} · 共 {{ floorRooms.length }} 间）
        </span>
      </div>
      <div v-if="hoveredRoom" class="hover-pill">
        <strong>{{ hoveredRoom.room_code }} {{ hoveredRoom.room_name }}</strong>
        <span>使用 {{ hoveredRoom.usable_area_sqm }}㎡ / 建筑 {{ hoveredRoom.gross_area_sqm }}㎡</span>
        <span>{{ getStyle(hoveredRoom).badgeText }}</span>
      </div>
      <div v-else class="muted-text">悬停查看空间指标，点击任意房间多边形打开台账与工单抽屉</div>
    </div>

    <div v-if="revisionMode" class="dxf-workbench">
      <label>旧版 DXF <input type="file" accept=".dxf,.txt" @change="setRevision($event, 0)" /></label>
      <label>新版 DXF <input type="file" accept=".dxf,.txt" @change="setRevision($event, 1)" /></label>
      <button class="btn btn-primary" :disabled="comparing || !revisions.every(Boolean)" @click="compareRevisions">生成对比</button>
      <p v-if="diffError" role="alert">{{ diffError }}</p>
      <template v-if="diff">
        <p>🟢 新增 · 🔴 拆除 · 🟠 面积或边界变更</p>
        <svg class="floorplan-svg" :viewBox="diff.view_box" aria-label="图纸版本差异">
          <polygon v-for="(layer, i) in diff.layers" :key="i" :points="layer.points"
            :fill="layer.color" fill-opacity="0.25" :stroke="layer.color" stroke-width="2"
            vector-effect="non-scaling-stroke" :stroke-dasharray="layer.version === 'old' ? '4 3' : undefined"><title>{{ layer.label }}</title></polygon>
        </svg>
        <p v-if="!diff.changes.length" role="status">未检测到变化</p>
        <ul v-else>
          <li v-for="(change, i) in diff.changes" :key="i">
            {{ changeNames[change.kind] }}：{{ change.old_rooms.join('、') || '—' }} → {{ change.new_rooms.join('、') || '—' }}（{{ change.delta_sqm }} ㎡）
          </li>
        </ul>
      </template>
    </div>
    <div v-else class="svg-stage">
      <div v-if="!dxfPreview" class="map-tools">
        <button type="button" :aria-pressed="projection === '2d'" @click="projection = '2d'">2D</button>
        <button type="button" :aria-pressed="projection === '2.5d'" @click="projection = '2.5d'">2.5D</button>
        <button type="button" :aria-pressed="selecting" @click="selecting = !selecting; projection = '2d'">框选</button>
        <template v-if="selectedIds.length">
          <select v-model="target" aria-label="调配目标部门">
            <option :value="null">释放至空置</option>
            <option v-for="department in departments" :key="department.id" :value="department.id">{{ department.name }}</option>
          </select>
          <button type="button" @click="emit('allocate', selectedIds, target)">为 {{ selectedIds.length }} 间创建草稿</button>
        </template>
        <button type="button" @click="zoom = 1; panX = 0; panY = 0">{{ Math.round(zoom * 100) }}%</button>
      </div>
      <!-- Live DXF Upload Preview Mode -->
      <svg
        v-if="dxfPreview"
        class="floorplan-svg"
        :viewBox="dxfPreview.view_box"
        role="img"
        aria-label="DXF 实时解析预览平面图"
      >
        <defs>
          <pattern id="cadGridPreview" width="30" height="30" patternUnits="userSpaceOnUse">
            <path d="M 30 0 L 0 0 0 30" fill="none" stroke="#e2e8f0" stroke-width="0.8" />
          </pattern>
        </defs>
        <rect width="100%" height="100%" fill="url(#cadGridPreview)" rx="10" />
        <g v-for="feature in dxfPreview.features" :key="feature.layer + feature.vertices[0]?.x + feature.vertices[0]?.y">
          <polyline :points="feature.vertices.map((point) => `${point.x},${point.y}`).join(' ')" fill="none"
            :stroke="feature.kind === 'egress' ? '#ef4444' : '#0ea5e9'" stroke-width="2" />
        </g>
        <g v-for="rm in dxfPreview.rooms" :key="rm.room_code" class="room-node">
          <path
            :d="rm.svg_path"
            fill="#0ea5e9"
            fill-opacity="0.24"
            stroke="#0284c7"
            stroke-width="2.2"
          />
          <text :x="rm.centroid.x" :y="rm.centroid.y - 6" text-anchor="middle" class="svg-room-code">
            {{ rm.room_code }} {{ rm.room_name }}
          </text>
          <text :x="rm.centroid.x" :y="rm.centroid.y + 13" text-anchor="middle" class="svg-room-area">
            {{ rm.usable_area_sqm }}㎡ (建筑 {{ rm.gross_area_sqm }}㎡)
          </text>
        </g>
      </svg>

      <!-- Standard Digital Twin Ledger SVG Map -->
      <svg
        v-else
        class="floorplan-svg"
        :viewBox="currentFloor?.svg_view_box || '0 0 1000 540'"
        role="img"
        aria-label="楼层空间资产数字孪生平面图"
        :class="{ 'map-isometric': projection === '2.5d' }"
        @wheel.prevent="zoomMap"
        @pointerdown="beginPan"
        @pointermove="movePan"
        @pointerup="endPan"
        @pointerleave="dragStart = null"
        @pointercancel="dragStart = null"
      >
        <defs>
          <pattern id="cadGrid" width="32" height="32" patternUnits="userSpaceOnUse">
            <path d="M 32 0 L 0 0 0 32" fill="none" stroke="#e2e8f0" stroke-width="0.8" />
          </pattern>
        </defs>
        <rect width="100%" height="100%" fill="url(#cadGrid)" rx="10" />

        <g
          v-for="room in floorRooms"
          :transform="`translate(${panX} ${panY}) translate(500 270) scale(${zoom}) translate(-500 -270)`"
          :key="room.id"
          class="room-node"
          :data-room-code="room.room_code"
          :class="{
            selected: room.id === selectedRoomId || selectedIds.includes(room.id),
            hovered: hoveredRoom?.id === room.id,
          }"
          @mouseenter="hoveredRoom = room"
          @mouseleave="hoveredRoom = null"
          @click="!selecting && emit('select-room', room)"
        >
          <path v-if="projection === '2.5d'" :d="room.svg_path" transform="translate(0 14)"
            :fill="getStyle(room).stroke" stroke="#475569" stroke-width="4" />
          <path
            :d="room.svg_path"
            :fill="getStyle(room).fill"
            :fill-opacity="selectedIds.includes(room.id) || room.id === selectedRoomId ? 0.55 : hoveredRoom?.id === room.id ? 0.36 : 0.22"
            :stroke="room.id === selectedRoomId ? '#0f172a' : getStyle(room).stroke"
            :stroke-width="room.id === selectedRoomId ? 3.4 : 2"
          />
          <text
            :x="room.centroid_x"
            :y="room.centroid_y - 7"
            text-anchor="middle"
            class="svg-room-code"
          >
            {{ room.room_code }}
          </text>
          <text
            :x="room.centroid_x"
            :y="room.centroid_y + 9"
            text-anchor="middle"
            class="svg-room-name"
          >
            {{ room.room_name }}
          </text>
          <text
            :x="room.centroid_x"
            :y="room.centroid_y + 24"
            text-anchor="middle"
            class="svg-room-area"
          >
            {{ room.usable_area_sqm }}㎡ · {{ room.workstation_capacity }}工位
          </text>
        </g>
        <rect v-if="selection" v-bind="selection" fill="#0ea5e9" fill-opacity="0.15" stroke="#0284c7" stroke-dasharray="5 3" pointer-events="none" />
      </svg>
    </div>

    <div class="legend-bar">
      <span class="legend-title">图例说明：</span>
      <span v-for="item in legendItems" :key="item.key" class="legend-chip">
        <i class="legend-dot" :style="{ backgroundColor: item.color }" />
        {{ item.label }}
      </span>
    </div>
  </section>
</template>
