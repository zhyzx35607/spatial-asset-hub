<script setup lang="ts">
import { computed, ref } from 'vue'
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
}>()

const hoveredRoom = ref<Room | null>(null)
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

    <div class="svg-stage">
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
      >
        <defs>
          <pattern id="cadGrid" width="32" height="32" patternUnits="userSpaceOnUse">
            <path d="M 32 0 L 0 0 0 32" fill="none" stroke="#e2e8f0" stroke-width="0.8" />
          </pattern>
        </defs>
        <rect width="100%" height="100%" fill="url(#cadGrid)" rx="10" />

        <g
          v-for="room in floorRooms"
          :key="room.id"
          class="room-node"
          :data-room-code="room.room_code"
          :class="{
            selected: room.id === selectedRoomId,
            hovered: hoveredRoom?.id === room.id,
          }"
          @mouseenter="hoveredRoom = room"
          @mouseleave="hoveredRoom = null"
          @click="emit('select-room', room)"
        >
          <path
            :d="room.svg_path"
            :fill="getStyle(room).fill"
            :fill-opacity="room.id === selectedRoomId ? 0.45 : hoveredRoom?.id === room.id ? 0.36 : 0.22"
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
