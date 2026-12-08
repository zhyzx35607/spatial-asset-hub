<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import type {
  CheckoutAvailability,
  EquipmentCheckoutAsset,
  EquipmentCheckoutDetail,
  EquipmentCheckoutLoan,
  Room,
} from '../types/spatial'
import type { CatalogAsset } from '../types/roomAudit'

const props = defineProps<{
  live: boolean
  rooms: Room[]
  selectedRoomId: number | null
  initialAssetId?: string | null
}>()

const emit = defineEmits<{
  (event: 'select-room', room: Room): void
  (event: 'locate-asset', assetId: number): void
  (event: 'print-labels', assets: CatalogAsset[]): void
}>()

type CatalogFilter = CheckoutAvailability | 'all'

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
const assets = ref<EquipmentCheckoutAsset[]>([])
const selectedAssetId = ref<string | null>(null)
const labelSelection = ref<Record<string, EquipmentCheckoutAsset>>({})
const selectedDetail = ref<EquipmentCheckoutDetail | null>(null)
const loading = ref(false)
const detailLoading = ref(false)
const saving = ref(false)
const error = ref('')
const borrower = ref('')
const dueDate = ref(defaultDueDate())
const handoffNote = ref('')
const returnNote = ref('')

const roomOptions = computed(() => props.rooms)
const visibleAssets = computed(() => {
  const query = search.value.trim().toLocaleLowerCase()
  return assets.value.filter((asset) => {
    if (roomFilterId.value !== null && asset.assigned_room_id !== roomFilterId.value) return false
    if (!query) return true
    return [
      asset.asset_id,
      asset.name,
      asset.asset_type,
      asset.serial_number,
      asset.assigned_room_code,
      asset.assigned_room_name,
      asset.current_holder,
    ].some((value) => String(value ?? '').toLocaleLowerCase().includes(query))
  })
})

const selectedLabelCount = computed(() => Object.keys(labelSelection.value).length)
const allVisibleSelected = computed(() =>
  visibleAssets.value.length > 0
  && visibleAssets.value.every((asset) => Boolean(labelSelection.value[asset.asset_id])),
)

watch(() => [props.live, filter.value] as const, () => void loadAssets(), { immediate: true })
watch(() => [props.live, props.initialAssetId] as const, ([live, assetId]) => {
  if (live && assetId) {
    search.value = assetId
    void openAsset(assetId)
  }
}, { immediate: true })

function defaultDueDate(): string {
  const date = new Date()
  date.setDate(date.getDate() + 7)
  return localDateString(date)
}

function todayDate(): string {
  return localDateString(new Date())
}

function localDateString(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

async function loadAssets() {
  error.value = ''
  if (!props.live) {
    assets.value = []
    return
  }
  loading.value = true
  try {
    assets.value = await spatialApi.getEquipmentCheckoutAssets(filter.value)
  } catch (err) {
    error.value = (err as Error).message || '设备列表加载失败。'
  } finally {
    loading.value = false
  }
}

async function openAsset(assetId: string) {
  selectedAssetId.value = assetId
  selectedDetail.value = null
  error.value = ''
  borrower.value = ''
  dueDate.value = defaultDueDate()
  handoffNote.value = ''
  returnNote.value = ''
  detailLoading.value = true
  try {
    selectedDetail.value = await spatialApi.getEquipmentCheckoutAsset(assetId)
  } catch (err) {
    error.value = (err as Error).message || '设备借用记录加载失败。'
  } finally {
    detailLoading.value = false
  }
}

async function toggleAsset(asset: EquipmentCheckoutAsset) {
  if (selectedAssetId.value === asset.asset_id) {
    selectedAssetId.value = null
    selectedDetail.value = null
    error.value = ''
    return
  }
  await openAsset(asset.asset_id)
}

function isEquipmentLoan(value: unknown): value is EquipmentCheckoutLoan {
  if (!value || typeof value !== 'object') return false
  const loan = value as Partial<EquipmentCheckoutLoan>
  return typeof loan.id === 'number'
    && typeof loan.asset_id === 'string'
    && typeof loan.borrower === 'string'
    && typeof loan.due_date === 'string'
}

function dueStatus(value: string): 'overdue' | 'upcoming' | null {
  const due = value.slice(0, 10)
  const today = todayDate()
  if (due < today) return 'overdue'
  const windowEnd = new Date(`${today}T00:00:00`)
  windowEnd.setDate(windowEnd.getDate() + 7)
  return due <= localDateString(windowEnd) ? 'upcoming' : null
}

function showCurrentLoan(loan: EquipmentCheckoutLoan) {
  if (!selectedDetail.value) return
  const status = dueStatus(loan.due_date)
  const asset = selectedDetail.value.asset
  selectedDetail.value = {
    asset: {
      ...asset,
      availability: 'checked_out',
      current_holder: loan.borrower,
      checkout_due_date: loan.due_date,
      current_loan_id: loan.id,
      due_status: status,
    },
    current_loan: loan,
    history: [loan, ...selectedDetail.value.history.filter((item) => item.id !== loan.id)],
  }
  assets.value = assets.value.map((item) => item.asset_id === loan.asset_id
    ? {
      ...item,
      availability: 'checked_out',
      current_holder: loan.borrower,
      checkout_due_date: loan.due_date,
      current_loan_id: loan.id,
      due_status: status,
    }
    : item)
}

async function refreshAfterChange(
  assetId: string,
  nextFilter: Exclude<CatalogFilter, 'all'>,
) {
  const filterChanges = filter.value !== 'all' && filter.value !== nextFilter
  if (filterChanges) filter.value = nextFilter
  if (filterChanges) {
    selectedDetail.value = await spatialApi.getEquipmentCheckoutAsset(assetId)
  } else {
    const [detail] = await Promise.all([
      spatialApi.getEquipmentCheckoutAsset(assetId),
      loadAssets(),
    ])
    selectedDetail.value = detail
  }
}

async function checkOut() {
  const assetId = selectedAssetId.value
  if (!assetId) return
  saving.value = true
  error.value = ''
  try {
    await spatialApi.checkoutEquipmentAsset(assetId, {
      borrower: borrower.value.trim(),
      due_date: dueDate.value,
      handoff_note: handoffNote.value.trim(),
    })
    await refreshAfterChange(assetId, 'checked_out')
    error.value = ''
  } catch (err) {
    const apiError = err as Error & { status?: number; detail?: { current_loan?: unknown } }
    const currentLoan = apiError.status === 409 && isEquipmentLoan(apiError.detail?.current_loan)
      ? apiError.detail.current_loan
      : null
    if (currentLoan) {
      showCurrentLoan(currentLoan)
      error.value = '该设备已在其他会话中借出，当前借用记录已显示在下方。'
    } else {
      error.value = apiError.message || '设备借出失败。'
    }
  } finally {
    saving.value = false
  }
}

async function recordReturn() {
  const loan = selectedDetail.value?.current_loan
  const assetId = selectedAssetId.value
  if (!loan || !assetId) return
  saving.value = true
  error.value = ''
  try {
    await spatialApi.returnEquipmentCheckout(loan.id, returnNote.value.trim())
    returnNote.value = ''
    await refreshAfterChange(assetId, 'available')
  } catch (err) {
    error.value = (err as Error).message || '设备归还失败。'
  } finally {
    saving.value = false
  }
}

function availabilityOf(asset: EquipmentCheckoutAsset): CheckoutAvailability {
  return asset.due_status ?? asset.availability
}

function availabilityLabel(asset: EquipmentCheckoutAsset): string {
  switch (availabilityOf(asset)) {
    case 'checked_out': return '借出中'
    case 'overdue': return '已逾期'
    case 'upcoming': return '即将到期'
    default: return '可借用'
  }
}

function dateLabel(value: string | null | undefined): string {
  return value ? value.slice(0, 10) : '—'
}

function selectRoom(asset: EquipmentCheckoutAsset) {
  const room = props.rooms.find((item) => item.id === asset.assigned_room_id)
  if (room) emit('select-room', room)
}

function locateRoom(asset: EquipmentCheckoutAsset) {
  if (asset.assigned_room_id !== null) emit('locate-asset', asset.assigned_room_id)
}

function toggleLabelAsset(asset: EquipmentCheckoutAsset, selected: boolean) {
  const selection = { ...labelSelection.value }
  if (selected) selection[asset.asset_id] = asset
  else delete selection[asset.asset_id]
  labelSelection.value = selection
}

function toggleVisibleLabelAssets() {
  const selection = { ...labelSelection.value }
  for (const asset of visibleAssets.value) {
    if (allVisibleSelected.value) delete selection[asset.asset_id]
    else selection[asset.asset_id] = asset
  }
  labelSelection.value = selection
}

function printSelectedLabels() {
  const selected = Object.values(labelSelection.value)
  if (selected.length) emit('print-labels', selected)
}
</script>

<template>
  <section class="panel checkout-center">
    <div class="section-header">
      <div>
        <h3>资产借还与标签</h3>
        <p class="muted-text">按房间筛选设备，批量打印二维码标签，也可查看借还记录。</p>
      </div>
      <a v-if="live" class="btn btn-outline" :href="spatialApi.equipmentCurrentLoansCsvUrl()">导出当前借用 CSV</a>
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
          <select v-model.number="roomFilterId" class="input-text" aria-label="按房间筛选">
            <option :value="null">全部房间</option>
            <option v-for="room in roomOptions" :key="room.id" :value="room.id">{{ room.room_code }} · {{ room.room_name }}</option>
          </select>
        </label>
        <input v-model="search" class="input-text checkout-search" type="search" aria-label="搜索设备" placeholder="搜索名称、编号或借用人">
      </div>
    </div>

    <div class="checkout-label-actions">
      <span>已选择 {{ selectedLabelCount }} 台</span>
      <button class="btn btn-outline btn-xs" type="button" :disabled="!visibleAssets.length" @click="toggleVisibleLabelAssets">{{ allVisibleSelected ? '取消当前结果' : '全选当前结果' }}</button>
      <button class="btn btn-outline btn-xs" type="button" :disabled="!selectedLabelCount" @click="labelSelection = {}">清空选择</button>
      <button class="btn btn-primary btn-xs" data-testid="print-selected-asset-labels" type="button" :disabled="!live || !selectedLabelCount" @click="printSelectedLabels">打印所选标签</button>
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
            <th>所在房间</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <template v-for="asset in visibleAssets" :key="asset.asset_id">
            <tr :class="{ 'checkout-selected': selectedAssetId === asset.asset_id || (asset.assigned_room_id !== null && selectedRoomId === asset.assigned_room_id) }">
              <td>
                <input type="checkbox" :checked="Boolean(labelSelection[asset.asset_id])" :aria-label="`勾选 ${asset.asset_id} 打印标签`" @change="toggleLabelAsset(asset, ($event.target as HTMLInputElement).checked)">
              </td>
              <td>
                <a class="checkout-asset-link" :href="spatialApi.equipmentAssetDetailUrl(asset.asset_id)" target="_blank" rel="noopener">{{ asset.name }}</a>
                <div class="muted-text">{{ asset.asset_id }} · {{ asset.asset_type }}<span v-if="asset.serial_number"> · {{ asset.serial_number }}</span></div>
              </td>
              <td><span class="checkout-status" :class="`is-${availabilityOf(asset)}`">{{ availabilityLabel(asset) }}</span></td>
              <td>{{ asset.current_holder || '—' }}</td>
              <td>{{ dateLabel(asset.checkout_due_date) }}</td>
              <td>{{ asset.assigned_room_code || '未分配' }}</td>
              <td>
                <div class="checkout-row-actions">
                  <button class="btn btn-primary btn-xs" type="button" @click="toggleAsset(asset)">{{ selectedAssetId === asset.asset_id ? '收起详情' : '借出 / 查看详情' }}</button>
                  <button v-if="asset.assigned_room_id !== null" class="btn btn-outline btn-xs" type="button" @click="selectRoom(asset)">查看房间</button>
                  <button v-if="asset.assigned_room_id !== null" class="btn btn-outline btn-xs" type="button" :disabled="!live" @click="locateRoom(asset)">定位设备</button>
                </div>
              </td>
            </tr>
            <tr v-if="selectedAssetId === asset.asset_id" class="checkout-detail-row">
              <td colspan="7">
                <div v-if="detailLoading" class="empty-tip">正在加载借用记录…</div>
                <div v-else-if="selectedDetail" class="equipment-detail">
                  <div class="equipment-detail-heading">
                    <div>
                      <h4>{{ selectedDetail.asset.name }}</h4>
                      <span class="muted-text">{{ selectedDetail.asset.asset_id }} · {{ selectedDetail.asset.asset_type }}</span>
                    </div>
                    <a :href="spatialApi.equipmentAssetDetailUrl(selectedDetail.asset.asset_id)" target="_blank" rel="noopener">打开资产详情</a>
                  </div>

                  <form v-if="!selectedDetail.current_loan" class="checkout-form" @submit.prevent="checkOut">
                    <label>
                      借用人
                      <input v-model="borrower" class="input-text" type="text" maxlength="120" required autocomplete="name" placeholder="员工姓名">
                    </label>
                    <label>
                      归还日期
                      <input v-model="dueDate" class="input-text" type="date" :min="todayDate()" required>
                    </label>
                    <label class="checkout-full-width">
                      交接备注
                      <textarea v-model="handoffNote" class="input-text" rows="2" maxlength="1000" placeholder="设备状况或配件"></textarea>
                    </label>
                    <button class="btn btn-primary checkout-full-width" type="submit" :disabled="saving || !borrower.trim() || !dueDate">{{ saving ? '正在保存…' : '确认借出' }}</button>
                  </form>
                  <form v-else class="checkout-form" @submit.prevent="recordReturn">
                    <div class="checkout-current-loan checkout-full-width">
                      <strong>当前借用人 {{ selectedDetail.current_loan.borrower }}</strong>
                      <span>应还日期 {{ dateLabel(selectedDetail.current_loan.due_date) }}</span>
                      <a :href="spatialApi.equipmentCheckoutReceiptUrl(selectedDetail.current_loan.id)" target="_blank" rel="noopener">查看借用单</a>
                    </div>
                    <label class="checkout-full-width">
                      归还备注
                      <textarea v-model="returnNote" class="input-text" rows="2" maxlength="1000" placeholder="归还时的设备状况"></textarea>
                    </label>
                    <button class="btn btn-accent checkout-full-width" type="submit" :disabled="saving">{{ saving ? '正在保存…' : '确认归还' }}</button>
                  </form>

                  <div class="checkout-history">
                    <h5>借用记录</h5>
                    <p v-if="!selectedDetail.history.length" class="empty-tip">暂无借用记录。</p>
                    <ul v-else class="checkout-history-list">
                      <li v-for="loan in selectedDetail.history" :key="loan.id">
                        <div class="checkout-history-top">
                          <strong>{{ loan.borrower }}</strong>
                          <a :href="spatialApi.equipmentCheckoutReceiptUrl(loan.id)" target="_blank" rel="noopener">查看借用单</a>
                        </div>
                        <span>借出日期 {{ dateLabel(loan.checked_out_at) }} · 应还日期 {{ dateLabel(loan.due_date) }}</span>
                        <span v-if="loan.returned_at">归还日期 {{ dateLabel(loan.returned_at) }}</span>
                        <span v-if="loan.handoff_note">交接备注：{{ loan.handoff_note }}</span>
                        <span v-if="loan.return_note">归还备注：{{ loan.return_note }}</span>
                      </li>
                    </ul>
                  </div>
                </div>
              </td>
            </tr>
          </template>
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
  min-width: min(300px, 100%);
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
  color: #815b14;
  background: #fff8e6;
}

.checkout-error {
  color: #a12d35;
  background: #fff0f0;
}

.checkout-table tbody tr {
  cursor: default;
}

.checkout-table tbody tr.checkout-selected td {
  background: #f2f7fd;
}

.checkout-asset-link,
.equipment-detail-heading a,
.checkout-current-loan a,
.checkout-history-top a {
  color: var(--primary);
  font-weight: 650;
}

.checkout-detail-row td {
  padding: 0;
  background: #f8fafc;
}

.equipment-detail {
  padding: 18px 20px;
  border-top: 1px solid var(--border);
}

.equipment-detail-heading,
.checkout-history-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.equipment-detail-heading h4,
.checkout-history h5 {
  margin: 0;
}

.checkout-form {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-top: 16px;
}

.checkout-form label {
  display: grid;
  gap: 6px;
  color: var(--muted);
  font-size: 12px;
  font-weight: 600;
}

.checkout-form .input-text {
  width: 100%;
  box-sizing: border-box;
}

.checkout-full-width {
  grid-column: 1 / -1;
}

.checkout-current-loan {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 16px;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: #fff;
}

.checkout-history {
  margin-top: 18px;
}

.checkout-history-list {
  display: grid;
  gap: 8px;
  margin: 10px 0 0;
  padding: 0;
  list-style: none;
}

.checkout-history-list li {
  display: grid;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: #fff;
  font-size: 12px;
}

.checkout-history-top {
  font-size: 13px;
}

.checkout-row-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.checkout-status {
  display: inline-flex;
  align-items: center;
  padding: 4px 8px;
  border-radius: 999px;
  color: #1d6b4f;
  background: #e7f6ef;
  font-size: 11px;
  font-weight: 700;
  white-space: nowrap;
}

.checkout-status.is-checked_out,
.checkout-status.is-upcoming {
  color: #8a5b0a;
  background: #fff4d9;
}

.checkout-status.is-overdue {
  color: #a12d35;
  background: #ffe8e8;
}

@media (max-width: 780px) {
  .checkout-filter-bar {
    display: grid;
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

  .checkout-form {
    grid-template-columns: 1fr;
  }

  .checkout-full-width {
    grid-column: auto;
  }

  .equipment-detail {
    padding: 14px 10px;
  }
}
</style>
