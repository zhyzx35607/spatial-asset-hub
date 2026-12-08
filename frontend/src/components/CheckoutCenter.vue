<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import type {
  CheckoutAvailability,
  EquipmentCheckoutAsset,
  EquipmentCheckoutDetail,
  EquipmentCheckoutLoan,
  EquipmentCheckoutLoanFilters,
  EquipmentCheckoutLoanRow,
  EquipmentLoanStatus,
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

const catalogFilters: Array<{ value: CatalogFilter; label: string }> = [
  { value: 'all', label: '全部设备' },
  { value: 'available', label: '可借用' },
  { value: 'checked_out', label: '借出中' },
  { value: 'overdue', label: '已逾期' },
  { value: 'upcoming', label: '即将到期' },
]

const loanStatuses: Array<{ value: EquipmentLoanStatus; label: string }> = [
  { value: 'checked_out', label: '全部在借' },
  { value: 'upcoming', label: '即将到期' },
  { value: 'overdue', label: '已逾期' },
  { value: 'returned', label: '已归还' },
  { value: 'all', label: '全部记录' },
]

const catalogFilter = ref<CatalogFilter>('all')
const roomFilterId = ref<number | null>(null)
const assetSearch = ref('')
const borrowerFilter = ref('')
const dueFrom = ref('')
const dueTo = ref('')
const loanStatus = ref<EquipmentLoanStatus>('checked_out')
const assets = ref<EquipmentCheckoutAsset[]>([])
const selectedAssetId = ref<string | null>(null)
const selectedAssetIds = ref<string[]>([])
const selectedDetail = ref<EquipmentCheckoutDetail | null>(null)
const loans = ref<EquipmentCheckoutLoanRow[]>([])
const assetsLoading = ref(false)
const loansLoading = ref(false)
const detailLoading = ref(false)
const saving = ref(false)
const error = ref('')
const borrower = ref('')
const handledBy = ref('')
const dueDate = ref(defaultDueDate())
const handoffNote = ref('')
const returnHandledBy = ref('')
const returnNote = ref('')

const roomOptions = computed(() => props.rooms)
const visibleAssets = computed(() => {
  const query = assetSearch.value.trim().toLocaleLowerCase()
  return assets.value.filter((asset) => {
    if (catalogFilter.value !== 'all' && assetAvailability(asset) !== catalogFilter.value) return false
    if (roomFilterId.value !== null && asset.assigned_room_id !== roomFilterId.value) return false
    if (!query) return true
    return [asset.asset_id, asset.name, asset.asset_type, asset.serial_number ?? '', asset.assigned_room_code ?? '', asset.assigned_room_name ?? '', asset.current_holder ?? '']
      .some((value) => value.toLocaleLowerCase().includes(query))
  })
})
const allVisibleSelected = computed(() =>
  visibleAssets.value.length > 0 && visibleAssets.value.every((asset) => selectedAssetIds.value.includes(asset.asset_id)),
)

const selectedLabelAssets = computed(() => assets.value.filter((asset) => selectedAssetIds.value.includes(asset.asset_id)))
const loanFilters = computed<EquipmentCheckoutLoanFilters>(() => ({
  borrower: borrowerFilter.value.trim() || undefined,
  due_from: dueFrom.value || undefined,
  due_to: dueTo.value || undefined,
  status: loanStatus.value,
}))
const csvUrl = computed(() => spatialApi.equipmentLoansCsvUrl(loanFilters.value))
const selectedAsset = computed(() => selectedDetail.value?.asset ?? null)
const dateRangeValid = computed(() => !dueFrom.value || !dueTo.value || dueFrom.value <= dueTo.value)

watch(() => [props.live, catalogFilter.value] as const, () => void loadAssets(), { immediate: true })
watch(() => [props.live, borrowerFilter.value, dueFrom.value, dueTo.value, loanStatus.value] as const, () => void loadLoans(), { immediate: true })
watch(() => [props.live, props.initialAssetId] as const, ([live, assetId]) => {
  if (live && assetId) {
    assetSearch.value = assetId
    void openAsset(assetId)
  }
}, { immediate: true })

watch(() => props.live, (live) => {
  if (!live) {
    assets.value = []
    loans.value = []
  }
})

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
  if (!props.live) {
    assets.value = []
    return
  }
  assetsLoading.value = true
  try {
    assets.value = await spatialApi.getEquipmentCheckoutAssets('all')
  } catch (err) {
    error.value = `设备列表加载失败：${(err as Error).message || '请稍后重试。'}`
  } finally {
    assetsLoading.value = false
  }
}

async function loadLoans() {
  if (!props.live) {
    loans.value = []
    return
  }
  if (!dateRangeValid.value) {
    loans.value = []
    return
  }
  loansLoading.value = true
  try {
    loans.value = await spatialApi.getEquipmentCheckoutLoans(loanFilters.value)
  } catch (err) {
    error.value = `借用清单加载失败：${(err as Error).message || '请稍后重试。'}`
  } finally {
    loansLoading.value = false
  }
}

async function openAsset(assetId: string) {
  selectedAssetId.value = assetId
  selectedDetail.value = null
  error.value = ''
  borrower.value = ''
  handledBy.value = ''
  dueDate.value = defaultDueDate()
  handoffNote.value = ''
  returnHandledBy.value = ''
  returnNote.value = ''
  detailLoading.value = true
  try {
    selectedDetail.value = await spatialApi.getEquipmentCheckoutAsset(assetId)
  } catch (err) {
    error.value = `设备详情加载失败：${(err as Error).message || '请稍后重试。'}`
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

function assetAvailability(asset: EquipmentCheckoutAsset): CheckoutAvailability {
  if (asset.availability === 'checked_out' && asset.due_status) return asset.due_status
  return asset.availability
}

function loanStatusLabel(status: EquipmentCheckoutLoanRow['status']): string {
  switch (status) {
    case 'returned': return '已归还'
    case 'overdue': return '已逾期'
    case 'upcoming': return '即将到期'
    default: return '借出中'
  }
}

function dateLabel(value: string | null | undefined): string {
  return value ? value.slice(0, 10) : '—'
}

function dateTimeLabel(value: string | null | undefined): string {
  if (!value) return '—'
  const timestamp = new Date(value)
  return Number.isNaN(timestamp.getTime())
    ? value.replace('T', ' ')
    : timestamp.toLocaleString('zh-CN', {
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
      })
}

function toCatalogAsset(asset: EquipmentCheckoutAsset): CatalogAsset {
  return {
    asset_id: asset.asset_id,
    name: asset.name,
    asset_type: asset.asset_type,
    serial_number: asset.serial_number,
    assigned_room_id: asset.assigned_room_id,
    assigned_room_code: asset.assigned_room_code,
    assigned_room_name: asset.assigned_room_name,
    availability: asset.availability,
    current_holder: asset.current_holder,
    checkout_due_date: asset.checkout_due_date,
    due_status: asset.due_status,
    current_loan_id: asset.current_loan_id,
  }
}

function selectAsset(asset: EquipmentCheckoutAsset) {
  void openAsset(asset.asset_id)
}

function toggleSelectedAsset(assetId: string) {
  selectedAssetIds.value = selectedAssetIds.value.includes(assetId)
    ? selectedAssetIds.value.filter((id) => id !== assetId)
    : [...selectedAssetIds.value, assetId]
}

function toggleVisibleAssets() {
  const visibleIds = visibleAssets.value.map((asset) => asset.asset_id)
  selectedAssetIds.value = allVisibleSelected.value
    ? selectedAssetIds.value.filter((id) => !visibleIds.includes(id))
    : [...new Set([...selectedAssetIds.value, ...visibleIds])]
}

async function submitCheckout() {
  if (!selectedAsset.value || !borrower.value.trim() || !handledBy.value.trim()) return
  error.value = ''
  saving.value = true
  try {
    await spatialApi.checkoutEquipmentAsset(selectedAsset.value.asset_id, {
      borrower: borrower.value.trim(),
      handled_by: handledBy.value.trim(),
      due_date: dueDate.value,
      handoff_note: handoffNote.value.trim(),
    })
    borrower.value = ''
    handledBy.value = ''
    handoffNote.value = ''
    await Promise.all([openAsset(selectedAsset.value.asset_id), loadAssets(), loadLoans()])
  } catch (err) {
    const checkoutError = err as Error & { status?: number }
    const message = checkoutError.status === 409
      ? '该设备已被借出，请先归还当前借用。'
      : `登记借出失败：${checkoutError.message || '请稍后重试。'}`
    if (checkoutError.status === 409) {
      const assetId = selectedAsset.value.asset_id
      await Promise.all([openAsset(assetId), loadAssets(), loadLoans()])
    }
    error.value = message
  } finally {
    saving.value = false
  }
}

async function submitReturn(loan: EquipmentCheckoutLoan) {
  if (!selectedAsset.value || !returnHandledBy.value.trim()) return
  error.value = ''
  saving.value = true
  try {
    await spatialApi.returnEquipmentCheckout(loan.id, {
      handled_by: returnHandledBy.value.trim(),
      return_note: returnNote.value.trim(),
    })
    returnHandledBy.value = ''
    returnNote.value = ''
    await Promise.all([openAsset(selectedAsset.value.asset_id), loadAssets(), loadLoans()])
  } catch (err) {
    error.value = `登记归还失败：${(err as Error).message || '请稍后重试。'}`
  } finally {
    saving.value = false
  }
}

async function refreshDashboard() {
  error.value = ''
  await Promise.all([loadAssets(), loadLoans()])
  if (selectedAssetId.value) await openAsset(selectedAssetId.value)
}
</script>

<template>
  <section class="panel checkout-center">
    <div class="section-header">
      <div>
        <h3>资产借还看板</h3>
        <p class="muted-text">查看在借、到期和逾期设备，也可登记借出、办理归还和打印资产二维码标签。</p>
      </div>
      <div class="checkout-header-actions">
        <a v-if="live && dateRangeValid" class="btn btn-outline" :href="csvUrl">导出筛选清单</a>
        <button v-else-if="live" class="btn btn-outline" type="button" disabled>导出筛选清单</button>
        <button v-if="live" class="btn btn-outline" type="button" :disabled="assetsLoading || loansLoading" @click="refreshDashboard">刷新清单</button>
      </div>
    </div>

    <h4 class="checkout-subheading">借用清单</h4>
    <div class="checkout-loan-filters">
      <label>
        <span>借用人</span>
        <input v-model="borrowerFilter" class="input-text" type="search" aria-label="按借用人筛选" placeholder="输入借用人姓名">
      </label>
      <label>
        <span>到期日从</span>
        <input v-model="dueFrom" class="input-text" type="date" aria-label="到期日开始">
      </label>
      <label>
        <span>到期日到</span>
        <input v-model="dueTo" class="input-text" type="date" aria-label="到期日结束">
      </label>
      <label>
        <span>状态</span>
        <select v-model="loanStatus" class="input-text" aria-label="按状态筛选借用记录">
          <option v-for="option in loanStatuses" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
      </label>
    </div>
    <p v-if="!dateRangeValid" class="checkout-error" role="alert">到期日开始日期不能晚于结束日期。</p>
    <p v-if="!live" class="checkout-offline">演示模式下借用清单为只读；连接实时后台后可登记借还并导出。</p>
    <p v-if="error" class="checkout-error" role="alert">{{ error }}</p>
    <div v-if="loansLoading" class="empty-tip">正在加载借用清单…</div>
    <div v-else-if="!loans.length" class="empty-tip">没有符合筛选条件的借用记录。</div>
    <div v-else class="table-wrap">
      <table class="data-table checkout-table">
        <thead>
          <tr><th>设备</th><th>借用人</th><th>经办人</th><th>借出时间</th><th>预计归还日</th><th>状态</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="loan in loans" :key="loan.id">
            <td>
              <a class="checkout-asset-link" :href="spatialApi.equipmentAssetDetailUrl(loan.asset_id)">{{ loan.name }}</a>
              <div class="muted-text">{{ loan.asset_id }}<span v-if="loan.assigned_room_code"> · {{ loan.assigned_room_code }}</span></div>
            </td>
            <td>{{ loan.borrower }}</td>
            <td>{{ loan.handled_by || '—' }}</td>
            <td>{{ dateTimeLabel(loan.checked_out_at) }}</td>
            <td>{{ dateLabel(loan.due_date) }}</td>
            <td>
              <span class="checkout-status" :class="`is-${loan.status}`">{{ loanStatusLabel(loan.status) }}</span>
              <span v-if="loan.status === 'overdue'" class="muted-text">逾期 {{ loan.overdue_days }} 天</span>
            </td>
            <td><button class="btn btn-outline btn-xs" type="button" @click="openAsset(loan.asset_id)">查看借还</button></td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="checkout-assets-heading">
      <div>
        <h4 class="checkout-subheading">设备登记与二维码标签</h4>
        <p class="muted-text">已借出设备会显示当前借用信息。办理归还后才能登记下一次借用。</p>
      </div>
      <div class="checkout-filters" role="group" aria-label="按设备借用状态筛选">
        <button
          v-for="option in catalogFilters"
          :key="option.value"
          type="button"
          class="btn btn-outline"
          :class="{ active: catalogFilter === option.value }"
          :aria-pressed="catalogFilter === option.value"
          @click="catalogFilter = option.value"
        >{{ option.label }}</button>
        <label class="checkout-room-filter">
          <span>房间</span>
          <select v-model.number="roomFilterId" class="input-text" aria-label="按房间筛选">
            <option :value="null">全部房间</option>
            <option v-for="room in roomOptions" :key="room.id" :value="room.id">{{ room.room_code }} · {{ room.room_name }}</option>
          </select>
        </label>
        <input v-model="assetSearch" class="input-text checkout-search" type="search" aria-label="搜索设备" placeholder="搜索设备名称、编号或借用人">
      </div>
    </div>

    <div class="checkout-label-actions">
      <span>已勾选 {{ selectedAssetIds.length }} 台</span>
      <button class="btn btn-outline btn-xs" type="button" :disabled="!visibleAssets.length" @click="toggleVisibleAssets">{{ allVisibleSelected ? '取消当前结果' : '全选当前结果' }}</button>
      <button class="btn btn-outline btn-xs" type="button" :disabled="!selectedAssetIds.length" @click="selectedAssetIds = []">清空勾选</button>
      <button class="btn btn-primary btn-xs" data-testid="print-selected-asset-labels" type="button" :disabled="!live || !selectedAssetIds.length" @click="emit('print-labels', selectedLabelAssets.map(toCatalogAsset))">打印所选标签</button>
    </div>

    <div v-if="assetsLoading" class="empty-tip">正在加载设备…</div>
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
          <tr :class="{ 'checkout-selected': selectedAssetId === asset.asset_id }">
            <td>
              <input
                type="checkbox"
                :checked="selectedAssetIds.includes(asset.asset_id)"
                :aria-label="`勾选 ${asset.asset_id} 打印标签`"
                @change="toggleSelectedAsset(asset.asset_id)"
              >
            </td>
            <td>
              <a class="checkout-asset-link" :href="spatialApi.equipmentAssetDetailUrl(asset.asset_id)">{{ asset.name }}</a>
              <div class="muted-text">{{ asset.asset_id }} · {{ asset.asset_type }}<span v-if="asset.assigned_room_code"> · {{ asset.assigned_room_code }}</span></div>
            </td>
            <td><span class="checkout-status" :class="`is-${assetAvailability(asset)}`">{{ availabilityLabel({ availability: assetAvailability(asset) }) }}</span></td>
            <td>{{ asset.current_holder || '—' }}</td>
            <td>{{ dateLabel(asset.checkout_due_date) }}</td>
            <td>
              <div class="checkout-row-actions">
                <button class="btn btn-primary btn-xs" type="button" @click="selectAsset(asset)">登记借还</button>
                <button class="btn btn-outline btn-xs" type="button" :disabled="!live || asset.assigned_room_id === null" @click="emit('locate-asset', asset.assigned_room_id!)">定位房间</button>
              </div>
            </td>
          </tr>
          <tr v-if="selectedAssetId === asset.asset_id" class="checkout-detail-row">
            <td colspan="6">
              <div class="equipment-detail">
                <div class="equipment-detail-heading">
                  <div>
                    <h4>{{ selectedAsset?.name || asset.name }} 借还记录</h4>
                    <a class="checkout-asset-link" :href="spatialApi.equipmentAssetDetailUrl(asset.asset_id)">打开资产二维码页面</a>
                  </div>
                  <button class="btn btn-outline btn-xs" type="button" @click="selectedAssetId = null; selectedDetail = null">关闭</button>
                </div>
                <div v-if="detailLoading" class="empty-tip">正在加载借还记录…</div>
                <template v-else-if="selectedDetail">
                  <div v-if="selectedDetail.current_loan" class="checkout-current-loan">
                    <strong>当前借用：{{ selectedDetail.current_loan.borrower }}</strong>
                    <span>经办人：{{ selectedDetail.current_loan.handled_by || '—' }}</span>
                    <span>借出时间：{{ dateTimeLabel(selectedDetail.current_loan.checked_out_at) }}</span>
                    <span>预计归还：{{ dateLabel(selectedDetail.current_loan.due_date) }}</span>
                    <span v-if="selectedDetail.current_loan.handoff_note">备注：{{ selectedDetail.current_loan.handoff_note }}</span>
                    <a :href="spatialApi.equipmentCheckoutReceiptUrl(selectedDetail.current_loan.id)">查看借用凭据</a>
                  </div>
                  <p v-else class="muted-text">当前没有未归还借用记录。</p>

                  <form v-if="live && !selectedDetail.current_loan" class="checkout-form" @submit.prevent="submitCheckout">
                    <label>借用人<input v-model="borrower" class="input-text" autocomplete="name" required maxlength="120"></label>
                    <label>借出经办人<input v-model="handledBy" class="input-text" required maxlength="120"></label>
                    <label>预计归还日<input v-model="dueDate" class="input-text" type="date" :min="todayDate()" required></label>
                    <label class="checkout-full-width">借出备注<textarea v-model="handoffNote" class="input-text" rows="2" maxlength="1000"></textarea></label>
                    <button class="btn btn-primary" type="submit" :disabled="saving || !borrower.trim() || !handledBy.trim()">登记借出</button>
                  </form>

                  <form v-if="live && selectedDetail.current_loan" class="checkout-form" @submit.prevent="submitReturn(selectedDetail.current_loan)">
                    <label>归还经办人<input v-model="returnHandledBy" class="input-text" required maxlength="120"></label>
                    <label class="checkout-full-width">归还备注<textarea v-model="returnNote" class="input-text" rows="2" maxlength="1000"></textarea></label>
                    <button class="btn btn-primary" type="submit" :disabled="saving || !returnHandledBy.trim()">登记归还</button>
                  </form>

                  <div v-if="selectedDetail.history.length" class="checkout-history">
                    <h5>历史借用记录</h5>
                    <ul class="checkout-history-list">
                      <li v-for="loan in selectedDetail.history" :key="loan.id">
                        <div class="checkout-history-top"><strong>{{ loan.borrower }}</strong><span>{{ loan.returned_at ? '已归还' : '借出中' }}</span></div>
                        <div>借出：{{ dateTimeLabel(loan.checked_out_at) }} · 经办人：{{ loan.handled_by || '—' }}</div>
                        <div>预计归还：{{ dateLabel(loan.due_date) }}<span v-if="loan.returned_at"> · 实际归还：{{ dateTimeLabel(loan.returned_at) }}</span></div>
                        <div v-if="loan.handoff_note">借出备注：{{ loan.handoff_note }}</div>
                        <div v-if="loan.return_note">归还备注：{{ loan.return_note }}</div>
                        <div v-if="loan.return_handled_by">归还经办人：{{ loan.return_handled_by }}</div>
                      </li>
                    </ul>
                  </div>
                </template>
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
.checkout-header-actions {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.checkout-loan-filters {
  display: grid;
  grid-template-columns: repeat(4, minmax(150px, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}

.checkout-loan-filters label {
  display: grid;
  gap: 4px;
  color: var(--muted);
  font-size: 12px;
}

.checkout-loan-filters .input-text {
  width: 100%;
  box-sizing: border-box;
}

.checkout-subheading {
  margin: 18px 0 10px;
}

.checkout-assets-heading {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 24px;
}

.checkout-assets-heading .checkout-subheading {
  margin-top: 0;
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
  .checkout-header-actions,
  .checkout-assets-heading {
    align-items: stretch;
  }

  .checkout-loan-filters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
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

@media (max-width: 480px) {
  .checkout-loan-filters {
    grid-template-columns: 1fr;
  }
}
</style>
