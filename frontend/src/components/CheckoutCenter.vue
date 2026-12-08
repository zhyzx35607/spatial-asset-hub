<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import type { CheckoutAsset, CheckoutAvailability, CheckoutDueItem, Room } from '../types/spatial'

const props = defineProps<{
  live: boolean
  rooms: Room[]
  selectedRoomId: number | null
}>()

const emit = defineEmits<{
  (event: 'select-room', room: Room): void
  (event: 'locate-asset', assetId: number): void
  (event: 'print-labels', assetIds: number[]): void
}>()

type CatalogFilter = CheckoutAvailability | 'all'
type CheckoutCatalogRow = {
  id: number
  room_code: string
  room_name: string
  availability: CheckoutAvailability
  current_holder: string | null
  checkout_due_date: string | null
}

const filters: Array<{ value: CatalogFilter; label: string }> = [
  { value: 'all', label: '全部设备' },
  { value: 'available', label: '可借用' },
  { value: 'checked_out', label: '借出中' },
  { value: 'overdue', label: '已逾期' },
  { value: 'upcoming', label: '即将到期' },
]

const filter = ref<CatalogFilter>('all')
const roomFilterId = ref<number | null>(null)
const search = ref('')
const assets = ref<CheckoutAsset[]>([])
const dueItems = ref<CheckoutDueItem[]>([])
const loading = ref(false)
const error = ref('')
const selectedAssetIds = ref<number[]>([])

const catalogRows = computed<CheckoutCatalogRow[]>(() => {
  if (filter.value === 'overdue' || filter.value === 'upcoming') {
    return dueItems.value.map((item) => ({
      id: item.room_id,
      room_code: item.room_code,
      room_name: item.room_name,
      availability: item.status,
      current_holder: item.borrower,
      checkout_due_date: item.due_date,
    }))
  }
  return assets.value.map((asset) => ({
    id: asset.id,
    room_code: asset.room_code,
    room_name: asset.room_name,
    availability: asset.due_status ?? asset.availability ?? 'available',
    current_holder: asset.current_holder ?? null,
    checkout_due_date: asset.checkout_due_date ?? null,
  }))
})

const roomOptions = computed(() => props.rooms)
const visibleAssets = computed(() => {
  const query = search.value.trim().toLocaleLowerCase()
  return catalogRows.value.filter((asset) => {
    if (roomFilterId.value !== null && asset.id !== roomFilterId.value) return false
    if (!query) return true
    return [asset.room_code, asset.room_name, asset.current_holder ?? '']
      .some((value) => value.toLocaleLowerCase().includes(query))
  })
})
const allVisibleSelected = computed(() =>
  visibleAssets.value.length > 0 && visibleAssets.value.every((asset) => selectedAssetIds.value.includes(asset.id)),
)

async function loadAssets() {
  error.value = ''
  if (!props.live) {
    assets.value = props.rooms.map((room) => ({ ...room, availability: room.availability ?? 'available' }))
    dueItems.value = []
    return
  }
  loading.value = true
  try {
    if (filter.value === 'overdue' || filter.value === 'upcoming') {
      dueItems.value = await spatialApi.getDueCheckoutAssets(filter.value)
      assets.value = []
    } else {
      assets.value = await spatialApi.getCheckoutAssets(filter.value)
      dueItems.value = []
    }
  } catch (err) {
    error.value = (err as Error).message || '设备列表加载失败。'
  } finally {
    loading.value = false
  }
}

watch(() => [props.live, props.rooms, filter.value] as const, () => void loadAssets(), { immediate: true })

function availabilityLabel(asset: { availability: CheckoutAvailability }): string {
  switch (asset.availability) {
    case 'checked_out': return '借出中'
    case 'overdue': return '已逾期'
    case 'upcoming': return '即将到期'
    default: return '可借用'
  }
}

function dateLabel(value: string | null | undefined): string {
  return value ? value.slice(0, 10) : '—'
}

function selectAsset(asset: { id: number }) {
  const room = props.rooms.find((item) => item.id === asset.id)
  if (room) emit('select-room', room)
}

function toggleSelectedAsset(assetId: number) {
  selectedAssetIds.value = selectedAssetIds.value.includes(assetId)
    ? selectedAssetIds.value.filter((id) => id !== assetId)
    : [...selectedAssetIds.value, assetId]
}

function toggleVisibleAssets() {
  const visibleIds = visibleAssets.value.map((asset) => asset.id)
  selectedAssetIds.value = allVisibleSelected.value
    ? selectedAssetIds.value.filter((id) => !visibleIds.includes(id))
    : [...new Set([...selectedAssetIds.value, ...visibleIds])]
}
</script>

<template>
  <section class="panel checkout-center">
    <div class="section-header">
      <div>
        <h3>资产借还与标签</h3>
        <p class="muted-text">按房间筛选并勾选设备，可一次生成多张二维码标签；也可查看借还状态。</p>
      </div>
      <a v-if="live" class="btn btn-outline" :href="spatialApi.currentLoansCsvUrl()">导出当前借用 CSV</a>
    </div>

    <div class="filter-bar checkout-filter-bar">
      <div class="checkout-filters" role="group" aria-label="按借用状态筛选设备">
        <button
          v-for="option in filters"
          :key="option.value"
          type="button"
          class="btn btn-outline"
          :class="{ active: filter === option.value }"
          :aria-pressed="filter === option.value"
          @click="filter = option.value"
        >{{ option.label }}</button>
      </div>
      <div class="checkout-catalog-filters">
        <label class="checkout-room-filter">
          <span>房间</span>
          <select v-model="roomFilterId" class="input-text" aria-label="按房间筛选">
            <option :value="null">全部房间</option>
            <option v-for="room in roomOptions" :key="room.id" :value="room.id">{{ room.room_code }} · {{ room.room_name }}</option>
          </select>
        </label>
        <input v-model="search" class="input-text checkout-search" type="search" aria-label="搜索设备" placeholder="搜索名称、编号或借用人">
      </div>
    </div>

    <div class="checkout-label-actions">
      <span>已勾选 {{ selectedAssetIds.length }} 台</span>
      <button class="btn btn-outline btn-xs" type="button" :disabled="!visibleAssets.length" @click="toggleVisibleAssets">{{ allVisibleSelected ? '取消当前结果' : '全选当前结果' }}</button>
      <button class="btn btn-outline btn-xs" type="button" :disabled="!selectedAssetIds.length" @click="selectedAssetIds = []">清空勾选</button>
      <button class="btn btn-primary btn-xs" data-testid="print-selected-asset-labels" type="button" :disabled="!live || !selectedAssetIds.length" @click="emit('print-labels', [...selectedAssetIds])">打印所选标签</button>
    </div>

    <p v-if="!live" class="checkout-offline">演示设备仅供查看；连接实时后台后可使用借还记录和标签打印。</p>
    <p v-if="error" class="checkout-error" role="alert">{{ error }}</p>
    <div v-if="loading" class="empty-tip">正在加载设备…</div>
    <div v-else-if="!visibleAssets.length" class="empty-tip">没有符合筛选条件的设备。</div>
    <div v-else class="table-wrap">
      <table class="data-table checkout-table">
        <thead>
          <tr>
            <th><span class="sr-only">勾选打印标签</span></th>
            <th>设备</th>
            <th>借用状态</th>
            <th>当前借用人</th>
            <th>归还日期</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="asset in visibleAssets" :key="asset.id" :class="{ 'checkout-selected': selectedRoomId === asset.id }">
            <td>
              <input
                type="checkbox"
                :checked="selectedAssetIds.includes(asset.id)"
                :aria-label="`勾选 ${asset.room_code} 打印标签`"
                @change="toggleSelectedAsset(asset.id)"
              >
            </td>
            <td>
              <strong>{{ asset.room_code }} · {{ asset.room_name }}</strong>
              <div class="muted-text">资产编号 {{ asset.room_code }} · ID {{ asset.id }}</div>
            </td>
            <td><span class="checkout-status" :class="`is-${asset.availability ?? 'available'}`">{{ availabilityLabel(asset) }}</span></td>
            <td>{{ asset.current_holder || '—' }}</td>
            <td>{{ dateLabel(asset.checkout_due_date) }}</td>
            <td>
              <div class="checkout-row-actions">
                <button class="btn btn-primary btn-xs" type="button" @click="selectAsset(asset)">查看详情</button>
                <button class="btn btn-outline btn-xs" type="button" :disabled="!live" @click="emit('locate-asset', asset.id)">定位房间</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.checkout-filter-bar {
  justify-content: space-between;
  align-items: flex-start;
}

.checkout-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.checkout-filters .active {
  border-color: var(--primary);
  background: var(--primary);
  color: #fff;
}

.checkout-catalog-filters {
  display: flex;
  flex: 1;
  justify-content: flex-end;
  align-items: flex-end;
  gap: 10px;
}

.checkout-room-filter {
  display: grid;
  gap: 4px;
  color: var(--muted);
  font-size: 12px;
}

.checkout-room-filter select {
  min-width: 190px;
}

.checkout-search {
  min-width: min(280px, 100%);
}

.checkout-label-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 12px 0 0;
  color: var(--muted);
  font-size: 12px;
}

.checkout-label-actions span {
  margin-right: auto;
}

.checkout-table input[type='checkbox'] {
  width: 16px;
  height: 16px;
  accent-color: var(--primary);
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
}

.checkout-offline,
.checkout-error {
  margin: 12px 0 0;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 13px;
}

.checkout-offline {
  background: #f8fafc;
  color: #475569;
}

.checkout-error {
  background: #fef2f2;
  color: #b91c1c;
}

.checkout-table tbody tr {
  cursor: pointer;
}

.checkout-table tbody tr:hover,
.checkout-table tbody tr.checkout-selected {
  background: #eff6ff;
}

.checkout-row-actions {
  display: flex;
  gap: 6px;
  white-space: nowrap;
}

.checkout-status {
  display: inline-block;
  padding: 3px 9px;
  border-radius: 999px;
  background: #dcfce7;
  color: #166534;
  font-size: 11.5px;
  font-weight: 700;
  white-space: nowrap;
}

.checkout-status.is-checked_out,
.checkout-status.is-upcoming {
  background: #fef3c7;
  color: #92400e;
}

.checkout-status.is-overdue {
  background: #fee2e2;
  color: #991b1b;
}

@media (max-width: 760px) {
  .checkout-filter-bar {
    align-items: stretch;
  }

  .checkout-search {
    width: 100%;
  }
  .checkout-catalog-filters {
    width: 100%;
    flex-direction: column;
    align-items: stretch;
  }
  .checkout-room-filter select {
    width: 100%;
  }
  .checkout-label-actions {
    flex-wrap: wrap;
  }
  .checkout-row-actions {
    flex-wrap: wrap;
  }
}
</style>
