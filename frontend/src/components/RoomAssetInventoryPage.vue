<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import type { RoomAssetStatus, RoomInventoryAsset, RoomInventoryView } from '../types/roomAssets'
import type { CatalogAsset } from '../types/roomAudit'
import type { Floor, Room } from '../types/spatial'

const props = defineProps<{
  live: boolean
  rooms: Room[]
  floors: Floor[]
  initialRoomId?: number | null
}>()

const emit = defineEmits<{
  (event: 'print-labels', assets: CatalogAsset[]): void
}>()

const statuses: Array<{ value: RoomAssetStatus; label: string }> = [
  { value: 'all', label: '全部设备' },
  { value: 'available', label: '未借出' },
  { value: 'checked_out', label: '借用中' },
  { value: 'maintenance', label: '待维护' },
  { value: 'overdue', label: '已逾期' },
  { value: 'upcoming', label: '即将到期' },
]

const conditionLabels: Record<string, string> = {
  normal: '正常使用',
  observing: '观察使用',
  unavailable: '暂不可用',
  assessment_required: '待评估',
}
const maintenanceLabels: Record<string, string> = {
  pending: '待处理',
  in_progress: '维修中',
  completed: '已完成',
}

const selectedRoomId = ref<number | null>(null)
const statusFilter = ref<RoomAssetStatus>('all')
const inventory = ref<RoomInventoryView | null>(null)
const selectedLabelAssets = ref<CatalogAsset[]>([])
const loading = ref(false)
const error = ref('')
let requestVersion = 0

const selectedRoom = computed(() => props.rooms.find((room) => room.id === selectedRoomId.value) ?? null)
const selectedRoomFloor = computed(() => props.floors.find((floor) => floor.id === selectedRoom.value?.floor_id) ?? null)
const selectedAssetIds = computed(() => selectedLabelAssets.value.map((asset) => asset.asset_id))
const allVisibleSelected = computed(() => Boolean(inventory.value?.assets.length)
  && inventory.value!.assets.every((asset) => selectedAssetIds.value.includes(asset.asset_id)))

watch(() => [props.rooms, props.initialRoomId] as const, ([rooms, initialRoomId]) => {
  if (initialRoomId && rooms.some((room) => room.id === initialRoomId)) {
    selectedRoomId.value = initialRoomId
  } else if (!rooms.some((room) => room.id === selectedRoomId.value)) {
    selectedRoomId.value = rooms[0]?.id ?? null
  }
}, { immediate: true })

watch(() => [props.live, selectedRoomId.value, statusFilter.value] as const, () => void loadInventory(), { immediate: true })

async function loadInventory() {
  const version = ++requestVersion
  error.value = ''
  inventory.value = null
  if (!props.live || selectedRoomId.value === null) {
    loading.value = false
    return
  }
  loading.value = true
  try {
    const result = await spatialApi.getRoomInventory(selectedRoomId.value, statusFilter.value)
    if (version === requestVersion) inventory.value = result
  } catch (err) {
    if (version === requestVersion) error.value = (err as Error).message || '无法加载房间设备清单。'
  } finally {
    if (version === requestVersion) loading.value = false
  }
}

function conditionLabel(value: string) {
  return conditionLabels[value] ?? value
}

function maintenanceLabel(asset: RoomInventoryAsset) {
  if (asset.maintenance_status) return maintenanceLabels[asset.maintenance_status] ?? asset.maintenance_status
  if (asset.condition_status !== 'normal') return conditionLabel(asset.condition_status)
  return '无待维护事项'
}

function checkoutLabel(asset: RoomInventoryAsset) {
  if (asset.due_status === 'overdue') return '已逾期'
  if (asset.due_status === 'upcoming') return '即将到期'
  return asset.availability === 'checked_out' ? '借用中' : '未借出'
}

function dateLabel(value: string | null) {
  return value ? value.slice(0, 10) : '—'
}

function toCatalogAsset(asset: RoomInventoryAsset): CatalogAsset {
  return {
    asset_id: asset.asset_id,
    name: asset.name,
    asset_type: asset.asset_type,
    serial_number: asset.serial_number,
    assigned_room_id: asset.assigned_room_id,
    assigned_room_code: asset.assigned_room_code,
    assigned_room_name: asset.assigned_room_name,
    availability: asset.due_status === 'overdue' || asset.due_status === 'upcoming'
      ? asset.due_status
      : asset.availability,
    current_holder: asset.borrower || asset.current_holder,
    checkout_due_date: asset.checkout_due_date,
    due_status: asset.due_status === 'none' ? null : asset.due_status,
  }
}

function toggleSelectedAsset(asset: RoomInventoryAsset) {
  const selected = selectedLabelAssets.value.slice()
  const index = selected.findIndex((item) => item.asset_id === asset.asset_id)
  if (index >= 0) selected.splice(index, 1)
  else selected.push(toCatalogAsset(asset))
  selectedLabelAssets.value = selected
}

function toggleVisibleAssets() {
  if (!inventory.value) return
  const visibleIds = new Set(inventory.value.assets.map((asset) => asset.asset_id))
  if (allVisibleSelected.value) {
    selectedLabelAssets.value = selectedLabelAssets.value.filter((asset) => !visibleIds.has(asset.asset_id))
    return
  }
  const selectedIds = new Set(selectedLabelAssets.value.map((asset) => asset.asset_id))
  selectedLabelAssets.value = [
    ...selectedLabelAssets.value,
    ...inventory.value.assets.filter((asset) => !selectedIds.has(asset.asset_id)).map(toCatalogAsset),
  ]
}
</script>

<template>
  <section class="room-assets-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">空间资产 · 实时清单</p>
        <h2>房间设备清单</h2>
        <p class="page-description">选择房间，查看其中设备的借用与维护情况，并可直接打开设备详情。</p>
      </div>
      <label class="room-picker">
        <span>当前房间</span>
        <select v-model.number="selectedRoomId" aria-label="选择房间">
          <option v-for="room in rooms" :key="room.id" :value="room.id">
            {{ room.room_code }} · {{ room.room_name }}
          </option>
        </select>
      </label>
    </header>

    <div v-if="selectedRoom" class="selected-room-line">
      <strong>{{ selectedRoom.room_code }} · {{ selectedRoom.room_name }}</strong>
      <span>{{ selectedRoomFloor?.building_name ?? '—' }} · {{ selectedRoomFloor?.floor_label ?? '—' }}</span>
    </div>

    <div v-if="inventory" class="summary-grid" aria-label="房间设备状态汇总">
      <article class="summary-card total"><span>设备总数</span><strong>{{ inventory.counts.total }}</strong></article>
      <article class="summary-card"><span>未借出</span><strong>{{ inventory.counts.available }}</strong></article>
      <article class="summary-card"><span>借用中</span><strong>{{ inventory.counts.checked_out }}</strong></article>
      <article class="summary-card warning"><span>待维护</span><strong>{{ inventory.counts.maintenance }}</strong></article>
      <article class="summary-card warning"><span>已逾期</span><strong>{{ inventory.counts.overdue }}</strong></article>
      <article class="summary-card"><span>即将到期</span><strong>{{ inventory.counts.upcoming }}</strong></article>
    </div>

    <div class="inventory-toolbar">
      <div class="status-filters" role="group" aria-label="按设备状态筛选">
        <button
          v-for="status in statuses"
          :key="status.value"
          type="button"
          class="filter-button"
          :class="{ active: statusFilter === status.value }"
          :aria-pressed="statusFilter === status.value"
          @click="statusFilter = status.value"
        >
          {{ status.label }}
        </button>
      </div>
      <div class="inventory-actions">
        <span class="selection-count">已勾选 {{ selectedLabelAssets.length }} 台</span>
        <button type="button" class="refresh-button" :disabled="!inventory?.assets.length" @click="toggleVisibleAssets">
          {{ allVisibleSelected ? '取消当前结果' : '全选当前结果' }}
        </button>
        <button type="button" class="refresh-button" :disabled="!selectedLabelAssets.length" @click="selectedLabelAssets = []">清空勾选</button>
        <button data-testid="print-room-asset-labels" type="button" class="print-button" :disabled="!live || !selectedLabelAssets.length" @click="emit('print-labels', selectedLabelAssets)">打印所选标签</button>
        <button v-if="live" type="button" class="refresh-button" :disabled="loading" @click="loadInventory">
          {{ loading ? '正在刷新…' : '刷新清单' }}
        </button>
      </div>
    </div>

    <p v-if="error" class="state-message error-message" role="alert">{{ error }}</p>
    <p v-else-if="!live" class="state-message">连接空间资产服务后，可查看实时借用与维护状态。</p>
    <p v-else-if="loading" class="state-message">正在加载房间设备…</p>
    <p v-else-if="!rooms.length" class="state-message">当前没有可选房间。</p>
    <p v-else-if="!inventory?.assets.length" class="state-message">此房间暂无符合条件的设备。</p>

    <div v-else-if="inventory" class="asset-table-wrap">
      <table class="asset-table">
        <thead>
          <tr>
            <th><span class="sr-only">勾选打印标签</span></th>
            <th>设备</th>
            <th>借用情况</th>
            <th>维护状态</th>
            <th>设备状况</th>
            <th>详情</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="asset in inventory.assets" :key="asset.asset_id">
            <td>
              <input
                type="checkbox"
                :checked="selectedAssetIds.includes(asset.asset_id)"
                :aria-label="`勾选 ${asset.asset_id} 打印标签`"
                @change="toggleSelectedAsset(asset)"
              >
            </td>
            <td>
              <strong class="asset-name">{{ asset.name }}</strong>
              <span class="asset-number">{{ asset.asset_id }}</span>
              <span class="asset-type">{{ asset.asset_type }}<template v-if="asset.serial_number"> · {{ asset.serial_number }}</template></span>
            </td>
            <td>
              <span class="status-pill" :class="asset.due_status === 'overdue' ? 'danger' : asset.availability === 'checked_out' ? 'borrowed' : 'available'">{{ checkoutLabel(asset) }}</span>
              <span v-if="asset.borrower || asset.current_holder" class="detail-line">借用人：{{ asset.borrower || asset.current_holder }}</span>
              <span v-if="asset.checkout_due_date" class="detail-line">应还：{{ dateLabel(asset.checkout_due_date) }}</span>
            </td>
            <td>
              <span class="maintenance-label" :class="{ pending: asset.maintenance_status === 'pending' || asset.maintenance_status === 'in_progress' || asset.condition_status !== 'normal' }">
                {{ maintenanceLabel(asset) }}
              </span>
              <span v-if="asset.maintenance_due_date" class="detail-line">计划：{{ dateLabel(asset.maintenance_due_date) }}</span>
            </td>
            <td>{{ conditionLabel(asset.condition_status) }}</td>
            <td><a class="detail-link" :href="asset.asset_url || `/assets/${encodeURIComponent(asset.asset_id)}`" target="_blank" rel="noopener">打开详情 ↗</a></td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.room-assets-page { display: grid; gap: 18px; padding: 8px 0 24px; color: #243a32; }
.page-heading { display: flex; align-items: flex-end; justify-content: space-between; gap: 20px; }
.eyebrow { margin: 0 0 5px; color: #71847b; font-size: 11px; letter-spacing: .08em; }
h2 { margin: 0; font-size: 22px; }
.page-description { margin: 7px 0 0; color: #75857e; font-size: 13px; }
.room-picker { display: grid; gap: 6px; min-width: min(360px, 100%); color: #60736b; font-size: 12px; }
.room-picker select { min-height: 40px; padding: 0 12px; border: 1px solid #d9e4de; border-radius: 8px; background: white; color: #2b4037; font: inherit; }
.selected-room-line { display: flex; align-items: center; gap: 10px; color: #62746c; font-size: 12px; }
.selected-room-line strong { color: #344f43; font-size: 14px; }
.summary-grid { display: grid; grid-template-columns: repeat(6, minmax(100px, 1fr)); gap: 10px; }
.summary-card { display: grid; gap: 5px; min-height: 68px; padding: 12px 14px; border: 1px solid #e0e9e4; border-radius: 10px; background: #fff; }
.summary-card span { color: #75857e; font-size: 11px; }
.summary-card strong { color: #28463a; font-size: 22px; line-height: 1; }
.summary-card.total { background: #f3f8f5; }
.summary-card.warning strong { color: #a45c25; }
.inventory-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.inventory-actions { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 7px; }
.selection-count { color: #71827a; font-size: 12px; white-space: nowrap; }
.status-filters { display: flex; flex-wrap: wrap; gap: 7px; }
.filter-button, .refresh-button { min-height: 34px; padding: 0 12px; border: 1px solid #dce6e0; border-radius: 18px; background: #fff; color: #5c7067; font: inherit; font-size: 12px; cursor: pointer; }
.filter-button.active { border-color: #3b7960; background: #eaf4ee; color: #2c644b; font-weight: 700; }
.refresh-button { border-radius: 7px; white-space: nowrap; }
.refresh-button:disabled { opacity: .55; cursor: wait; }
.print-button { min-height: 34px; padding: 0 12px; border: 1px solid #2f7756; border-radius: 7px; background: #327d59; color: #fff; font: inherit; font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.print-button:disabled { opacity: .5; cursor: not-allowed; }
.state-message { margin: 0; padding: 30px 16px; border: 1px dashed #dce6e0; border-radius: 10px; color: #74847d; text-align: center; font-size: 13px; }
.error-message { border-color: #efc8c4; background: #fff8f7; color: #a84238; }
.asset-table-wrap { overflow-x: auto; border: 1px solid #e1e9e4; border-radius: 10px; background: #fff; }
.asset-table { width: 100%; border-collapse: collapse; text-align: left; }
.asset-table th { padding: 11px 14px; border-bottom: 1px solid #e6ede9; background: #f7faf8; color: #71827a; font-size: 11px; font-weight: 600; white-space: nowrap; }
.asset-table td { padding: 13px 14px; border-bottom: 1px solid #edf1ee; color: #40564b; font-size: 12px; vertical-align: middle; }
.asset-table tbody tr:last-child td { border-bottom: 0; }
.asset-table tbody tr:hover { background: #fbfdfc; }
.asset-name, .asset-number, .asset-type, .detail-line { display: block; }
.asset-name { color: #263d33; font-size: 13px; }
.asset-number { margin-top: 3px; color: #3d7861; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; }
.asset-type, .detail-line { margin-top: 4px; color: #829088; font-size: 11px; }
.status-pill { display: inline-flex; border-radius: 12px; padding: 4px 8px; background: #edf5ef; color: #397050; font-size: 11px; white-space: nowrap; }
.status-pill.borrowed { background: #fff4e7; color: #98601e; }
.status-pill.danger { background: #fff0ee; color: #ab483e; }
.maintenance-label { color: #557164; }
.maintenance-label.pending { color: #a25a24; font-weight: 600; }
.detail-link { color: #34775a; font-weight: 600; text-decoration: none; white-space: nowrap; }
.detail-link:hover { text-decoration: underline; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
@media (max-width: 900px) { .summary-grid { grid-template-columns: repeat(3, minmax(100px, 1fr)); } }
@media (max-width: 650px) { .page-heading, .inventory-toolbar { align-items: stretch; flex-direction: column; } .inventory-actions { justify-content: flex-start; } .room-picker { min-width: 0; } .summary-grid { grid-template-columns: repeat(2, minmax(100px, 1fr)); } }
</style>
