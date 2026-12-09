<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { equipmentReservationsApi } from '../services/equipmentReservations'
import type { EquipmentReservation, EquipmentReservationAsset } from '../services/equipmentReservations'
import type { EquipmentCheckoutAsset } from '../types/spatial'

const props = defineProps<{
  live: boolean
  assets: EquipmentCheckoutAsset[]
  sessionUser: string | null
  sessionRole: string | null
  initialAssetId?: string | null
}>()

const emit = defineEmits<{
  notify: [message: string, error?: boolean]
}>()

type View = 'schedule' | 'mine' | 'admin'

const view = ref<View>('schedule')
const reservableAssets = ref<EquipmentReservationAsset[]>([])
const schedule = ref<{ asset: EquipmentReservationAsset; reservations: EquipmentReservation[] } | null>(null)
const myReservations = ref<EquipmentReservation[]>([])
const allReservations = ref<EquipmentReservation[]>([])
const assetId = ref(props.initialAssetId ?? '')
const startsAt = ref(localDateTime())
const endsAt = ref(localDateTime(60))
const purpose = ref('')
const error = ref('')
const notice = ref('')
const loading = ref(false)
const saving = ref(false)

const canManage = computed(() => props.sessionRole === 'admin' || props.sessionRole === 'manager')
const canBook = computed(() => ['admin', 'manager', 'requester'].includes(props.sessionRole ?? ''))
const enabledIds = computed(() => new Set(reservableAssets.value.map((asset) => asset.asset_id)))
const visibleAssets = computed(() => props.assets.filter((asset) => canManage.value || (canBook.value && enabledIds.value.has(asset.asset_id))))
const selectedCatalogAsset = computed(() => props.assets.find((asset) => asset.asset_id === assetId.value) ?? null)
const selectedEnabled = computed(() => enabledIds.value.has(assetId.value))
const sortedReservations = computed(() => [...(schedule.value?.reservations ?? [])].sort((a, b) => a.starts_at.localeCompare(b.starts_at)))

watch(() => [props.live, props.sessionRole, props.sessionUser] as const, () => void loadData(), { immediate: true })
watch(() => props.assets, () => {
  if (!assetId.value && props.initialAssetId) assetId.value = props.initialAssetId
  if (!assetId.value && visibleAssets.value.length) assetId.value = visibleAssets.value[0].asset_id
}, { immediate: true })
watch(() => props.initialAssetId, (id) => {
  if (id) assetId.value = id
})
watch(assetId, () => void refreshSchedule())

function localDateTime(addMinutes = 0): string {
  const date = new Date(Date.now() + addMinutes * 60_000)
  const offset = date.getTimezoneOffset() * 60_000
  return new Date(date.getTime() - offset).toISOString().slice(0, 16)
}

function apiDateTime(value: string): string {
  return new Date(value).toISOString()
}

function timeLabel(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value.replace('T', ' ').slice(0, 16) : date.toLocaleString('zh-CN', { hour12: false })
}

function bookingError(err: unknown): string {
  const error = err as Error & { detail?: unknown }
  const detail = error.detail as { message?: string; conflicts?: EquipmentReservation[] } | undefined
  if (detail?.conflicts?.length) {
    const occupied = detail.conflicts.map((item) => `${timeLabel(item.starts_at)} 至 ${timeLabel(item.ends_at)}（${item.username}：${item.purpose}）`).join('；')
    return `${detail.message ?? error.message} 已有占用：${occupied}`
  }
  return error.message || '预约操作失败，请稍后重试。'
}

async function loadData() {
  error.value = ''
  schedule.value = null
  reservableAssets.value = []
  myReservations.value = []
  allReservations.value = []
  if (!props.live) {
    error.value = '连接资产服务后可查看和提交设备预约。'
    return
  }
  if (!props.sessionUser || !canBook.value) {
    error.value = '请使用有设备预约权限的账号登录。'
    return
  }

  loading.value = true
  try {
    const [enabled, mine, managed] = await Promise.all([
      equipmentReservationsApi.listAssets(),
      equipmentReservationsApi.listMine(),
      canManage.value ? equipmentReservationsApi.listForManagers() : Promise.resolve([]),
    ])
    reservableAssets.value = enabled
    myReservations.value = mine
    allReservations.value = managed ?? []
    if (!assetId.value || !visibleAssets.value.some((asset) => asset.asset_id === assetId.value)) {
      assetId.value = visibleAssets.value[0]?.asset_id ?? ''
    }
    await loadSchedule()
  } catch (err) {
    error.value = bookingError(err)
    emit('notify', error.value, true)
  } finally {
    loading.value = false
  }
}

async function loadSchedule() {
  if (!props.live || !canBook.value || !assetId.value) {
    schedule.value = null
    return
  }
  try {
    schedule.value = await equipmentReservationsApi.getSchedule(assetId.value)
  } catch (err) {
    schedule.value = null
    throw err
  }
}

async function refreshSchedule() {
  try {
    await loadSchedule()
  } catch (err) {
    error.value = bookingError(err)
    emit('notify', error.value, true)
  }
}

async function changeReservationSetting(enabled: boolean) {
  if (!assetId.value || !canManage.value) return
  saving.value = true
  error.value = ''
  try {
    await equipmentReservationsApi.setEnabled(assetId.value, enabled)
    reservableAssets.value = await equipmentReservationsApi.listAssets()
    await loadSchedule()
    notice.value = enabled ? '已开放该设备预约。' : '已关闭该设备预约。'
    emit('notify', notice.value)
  } catch (err) {
    error.value = bookingError(err)
    emit('notify', error.value, true)
  } finally {
    saving.value = false
  }
}

async function createReservation() {
  if (!assetId.value || !startsAt.value || !endsAt.value || !purpose.value.trim()) return
  saving.value = true
  error.value = ''
  notice.value = ''
  try {
    await equipmentReservationsApi.create(assetId.value, {
      starts_at: apiDateTime(startsAt.value),
      ends_at: apiDateTime(endsAt.value),
      purpose: purpose.value.trim(),
    })
    purpose.value = ''
    notice.value = '预约已提交。'
    emit('notify', notice.value)
    await Promise.all([loadSchedule(), loadMine(), loadManaged()])
  } catch (err) {
    error.value = bookingError(err)
    emit('notify', error.value, true)
  } finally {
    saving.value = false
  }
}

async function loadMine() {
  try {
    myReservations.value = await equipmentReservationsApi.listMine()
  } catch (err) {
    error.value = bookingError(err)
    emit('notify', error.value, true)
  }
}

async function loadManaged() {
  if (!canManage.value) return
  try {
    allReservations.value = await equipmentReservationsApi.listForManagers()
  } catch (err) {
    error.value = bookingError(err)
    emit('notify', error.value, true)
  }
}

async function cancelReservation(reservation: EquipmentReservation) {
  if (!window.confirm(`确定取消 ${reservation.asset_name} 的预约吗？`)) return
  saving.value = true
  error.value = ''
  try {
    await equipmentReservationsApi.cancel(reservation.id)
    notice.value = '预约已取消，该时段已恢复可用。'
    emit('notify', notice.value)
    await Promise.all([loadMine(), loadManaged(), loadSchedule()])
  } catch (err) {
    error.value = bookingError(err)
    emit('notify', error.value, true)
  } finally {
    saving.value = false
  }
}

function checkoutLabel(asset: EquipmentCheckoutAsset | null): string {
  if (!asset) return '未知'
  if (asset.availability === 'available') return '在库'
  if (asset.availability === 'overdue') return '借出逾期'
  if (asset.availability === 'upcoming') return '借出即将到期'
  return '借出中'
}

function showDateRange(reservation: EquipmentReservation): string {
  return `${timeLabel(reservation.starts_at)} 至 ${timeLabel(reservation.ends_at)}`
}
</script>

<template>
  <section class="panel equipment-reservations">
    <div class="reservation-heading">
      <div>
        <h2>共享设备预约</h2>
        <p class="muted-text">先查看设备已占用时段，再提交用途和时间。预约与借出记录分别管理。</p>
      </div>
      <div class="reservation-heading-user" v-if="sessionUser">当前账号：{{ sessionUser }}</div>
    </div>

    <p v-if="error" class="reservation-message reservation-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="reservation-message reservation-notice" role="status">{{ notice }}</p>

    <nav class="reservation-tabs" aria-label="预约页面">
      <button type="button" :class="{ active: view === 'schedule' }" @click="view = 'schedule'">设备日程与预约</button>
      <button data-testid="reservation-mine" type="button" :class="{ active: view === 'mine' }" @click="view = 'mine'; void loadMine()">我的预约</button>
      <button v-if="canManage" type="button" :class="{ active: view === 'admin' }" @click="view = 'admin'; void loadManaged()">设备预约管理</button>
    </nav>

    <div v-if="loading" class="reservation-empty">正在加载预约信息…</div>

    <template v-else-if="view === 'schedule'">
      <div v-if="!visibleAssets.length" class="reservation-empty">
        {{ canManage ? '设备目录为空。' : '当前没有开放预约的设备。' }}
      </div>
      <template v-else>
        <div class="reservation-controls">
          <label>
            设备
            <select v-model="assetId" class="input-text" aria-label="选择预约设备" data-testid="reservation-asset">
              <option v-for="asset in visibleAssets" :key="asset.asset_id" :value="asset.asset_id">
                {{ asset.asset_id }} · {{ asset.name }}
              </option>
            </select>
          </label>
          <div v-if="selectedCatalogAsset" class="reservation-equipment-status">
            <span class="reservation-status">实物状态：{{ checkoutLabel(selectedCatalogAsset) }}</span>
            <span class="reservation-status" :class="selectedEnabled ? 'is-open' : 'is-closed'">
              预约状态：{{ selectedEnabled ? '开放预约' : '未开放' }}
            </span>
          </div>
          <button v-if="canManage" class="btn btn-outline" type="button" :disabled="saving" @click="changeReservationSetting(!selectedEnabled)">
            {{ selectedEnabled ? '关闭预约' : '开放预约' }}
          </button>
        </div>

        <section class="reservation-section" aria-labelledby="occupied-title">
          <div class="reservation-section-heading">
            <div>
              <h3 id="occupied-title">已有占用</h3>
              <p class="muted-text">这里显示尚未取消的预约时段；实际借出状态见上方实物状态。</p>
            </div>
          </div>
          <div v-if="sortedReservations.length" class="reservation-list">
            <article v-for="item in sortedReservations" :key="item.id" class="reservation-card">
              <div class="reservation-card-main">
                <strong>{{ showDateRange(item) }}</strong>
                <span>{{ item.username }} · {{ item.purpose }}</span>
              </div>
            </article>
          </div>
          <p v-else class="reservation-empty">当前设备暂无预约占用。</p>
        </section>

        <form v-if="selectedEnabled && canBook" class="reservation-form" @submit.prevent="createReservation">
          <h3>提交预约</h3>
          <label>
            开始时间
            <input v-model="startsAt" class="input-text" type="datetime-local" required aria-label="预约开始时间" data-testid="reservation-start">
          </label>
          <label>
            结束时间
            <input v-model="endsAt" class="input-text" type="datetime-local" required aria-label="预约结束时间" data-testid="reservation-end">
          </label>
          <label class="reservation-full-width">
            使用用途
            <textarea v-model="purpose" class="input-text" rows="3" maxlength="500" required placeholder="例如：周五产品评审会议投影" aria-label="预约用途" data-testid="reservation-purpose"></textarea>
          </label>
          <button class="btn btn-primary reservation-full-width" type="submit" :disabled="saving" data-testid="reservation-submit">
            {{ saving ? '正在提交…' : '确认预约' }}
          </button>
        </form>
        <p v-else-if="canManage" class="reservation-empty">开放预约后，用户即可查看时段并提交预约。</p>
      </template>
    </template>

    <section v-else-if="view === 'mine'" class="reservation-section">
      <div class="reservation-section-heading">
        <div>
          <h3>我的预约</h3>
          <p class="muted-text">取消后设备日程会立即释放对应时段。</p>
        </div>
      </div>
      <div v-if="myReservations.length" class="reservation-list">
        <article v-for="item in myReservations" :key="item.id" class="reservation-card">
          <div class="reservation-card-main">
            <strong>{{ item.asset_name }} · {{ item.asset_id }}</strong>
            <span>{{ showDateRange(item) }}</span>
            <span>用途：{{ item.purpose }}</span>
          </div>
          <button class="btn btn-outline" type="button" :disabled="saving" data-testid="reservation-cancel" @click="cancelReservation(item)">取消预约</button>
        </article>
      </div>
      <p v-else class="reservation-empty">暂无即将使用的设备预约。</p>
    </section>

    <section v-else-if="view === 'admin' && canManage" class="reservation-section">
      <div class="reservation-section-heading">
        <div>
          <h3>全部设备预约</h3>
          <p class="muted-text">管理员和主管可查看所有预约；设备预约开关在设备日程中调整。</p>
        </div>
      </div>
      <div v-if="allReservations.length" class="reservation-list">
        <article v-for="item in allReservations" :key="item.id" class="reservation-card">
          <div class="reservation-card-main">
            <strong>{{ item.asset_name }} · {{ item.asset_id }}</strong>
            <span>{{ showDateRange(item) }} · {{ item.username }}</span>
            <span>用途：{{ item.purpose }}</span>
          </div>
          <span class="reservation-status is-open">未取消预约</span>
        </article>
      </div>
      <p v-else class="reservation-empty">暂无未取消预约。</p>
    </section>
  </section>
</template>

<style scoped>
.reservation-heading,
.reservation-heading-user,
.reservation-equipment-status,
.reservation-tabs,
.reservation-section-heading,
.reservation-card {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}

.reservation-heading,
.reservation-section-heading,
.reservation-card {
  justify-content: space-between;
}

.reservation-heading h2,
.reservation-section h3,
.reservation-form h3 {
  margin: 0 0 6px;
}

.reservation-heading p,
.reservation-section-heading p {
  margin: 0;
}

.reservation-heading-user,
.reservation-status {
  padding: 5px 9px;
  border-radius: 999px;
  background: #eef2f7;
  color: #475569;
  font-size: 12px;
  font-weight: 600;
}

.reservation-tabs {
  margin: 20px 0;
  border-bottom: 1px solid var(--border);
  gap: 8px;
}

.reservation-tabs button {
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: var(--muted);
  padding: 10px 12px;
  cursor: pointer;
  font: inherit;
}

.reservation-tabs button.active {
  border-color: var(--primary, #2563eb);
  color: var(--primary, #2563eb);
  font-weight: 700;
}

.reservation-controls,
.reservation-equipment-status {
  display: flex;
  align-items: end;
  gap: 12px;
  flex-wrap: wrap;
}

.reservation-controls label,
.reservation-form label {
  display: grid;
  gap: 6px;
  color: var(--muted);
  font-size: 12px;
  font-weight: 600;
}

.reservation-controls label {
  flex: 1 1 320px;
  max-width: 620px;
}

.reservation-equipment-status {
  align-items: center;
}

.reservation-status.is-open {
  background: #dcfce7;
  color: #166534;
}

.reservation-status.is-closed {
  background: #f1f5f9;
  color: #64748b;
}

.reservation-section,
.reservation-form {
  margin-top: 22px;
}

.reservation-form {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: #f8fafc;
}

.reservation-form h3,
.reservation-full-width {
  grid-column: 1 / -1;
}

.reservation-list {
  display: grid;
  gap: 10px;
  margin-top: 14px;
}

.reservation-card {
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: 9px;
  background: #fff;
}

.reservation-card-main {
  display: grid;
  gap: 4px;
  min-width: 220px;
}

.reservation-card-main span {
  color: var(--muted);
  font-size: 13px;
}

.reservation-empty {
  margin: 14px 0 0;
  padding: 14px;
  border: 1px dashed var(--border);
  border-radius: 8px;
  color: var(--muted);
}

.reservation-message {
  margin: 14px 0;
  padding: 11px 13px;
  border-radius: 8px;
}

.reservation-error {
  background: #fef2f2;
  color: #b91c1c;
}

.reservation-notice {
  background: #eff6ff;
  color: #1d4ed8;
}

@media (max-width: 680px) {
  .reservation-form {
    grid-template-columns: 1fr;
  }

  .reservation-form h3,
  .reservation-full-width {
    grid-column: auto;
  }
}
</style>
