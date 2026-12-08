<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import { maintenanceOrdersApi } from '../services/maintenanceOrdersApi'
import type { EquipmentCheckoutAsset, Role, Room } from '../types/spatial'
import type {
  EquipmentCondition,
  MaintenanceOrder,
  MaintenanceStatus,
} from '../types/maintenanceOrders'

const props = defineProps<{
  live: boolean
  rooms: Room[]
  actor: string
  role: Role
  initialAssetId?: string | null
  initialRoomId?: number | null
}>()

const memberOptions = [
  { value: 'maintainer.li', label: '李工 · 设备维修' },
  { value: 'maintainer.wang', label: '王工 · 设施维修' },
  { value: 'support.zhou', label: '周工 · 技术支持' },
]
const statusOptions: Array<{ value: MaintenanceStatus | ''; label: string }> = [
  { value: '', label: '全部状态' },
  { value: 'pending', label: '待处理' },
  { value: 'in_progress', label: '处理中' },
  { value: 'completed', label: '已完成' },
]
const conditionOptions: Array<{ value: EquipmentCondition; label: string }> = [
  { value: 'normal', label: '正常使用' },
  { value: 'observing', label: '观察使用' },
  { value: 'unavailable', label: '暂不可用' },
  { value: 'assessment_required', label: '待评估' },
]

const orders = ref<MaintenanceOrder[]>([])
const assets = ref<EquipmentCheckoutAsset[]>([])
const selectedOrder = ref<MaintenanceOrder | null>(null)
const roomFilterId = ref<number | null>(props.initialRoomId ?? null)
const assigneeFilter = ref('')
const statusFilter = ref<MaintenanceStatus | ''>('')
const showCreateForm = ref(Boolean(props.initialAssetId))
const assetId = ref(props.initialAssetId ?? '')
const description = ref('')
const discoveredAt = ref(localDateTime())
const assignee = ref(memberOptions[0].value)
const photo = ref<File | null>(null)
const recordNote = ref('')
const completionNote = ref('')
const actualCost = ref('')
const assetStatus = ref<EquipmentCondition | ''>('')
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const notice = ref('')

const filters = computed(() => ({
  room_id: roomFilterId.value,
  assignee: assigneeFilter.value,
  status: statusFilter.value,
}))
const selectedAsset = computed(() => assets.value.find((item) => item.asset_id === assetId.value) ?? null)
const canHandleSelected = computed(() => {
  if (!selectedOrder.value || props.role === 'auditor') return false
  return props.actor === selectedOrder.value.assignee || props.role === 'admin' || props.role === 'manager'
})

watch(() => [props.live, roomFilterId.value, assigneeFilter.value, statusFilter.value] as const, () => {
  void loadOrders()
}, { immediate: true })

watch(() => props.live, (live) => {
  if (live) void loadAssets()
  else assets.value = []
}, { immediate: true })

watch(() => props.initialAssetId, (id) => {
  if (id) {
    assetId.value = id
    showCreateForm.value = true
  }
})

watch(() => props.initialRoomId, (id) => {
  if (id) roomFilterId.value = id
})

function localDateTime(): string {
  const now = new Date()
  const offset = now.getTimezoneOffset() * 60_000
  return new Date(now.getTime() - offset).toISOString().slice(0, 16)
}

async function loadAssets() {
  if (!props.live) return
  try {
    assets.value = await spatialApi.getEquipmentCheckoutAssets('all')
    if (!assetId.value && roomFilterId.value !== null) {
      assetId.value = assets.value.find((asset) => asset.assigned_room_id === roomFilterId.value)?.asset_id ?? ''
    }
  } catch (err) {
    error.value = (err as Error).message || '设备列表加载失败。'
  }
}

async function loadOrders() {
  if (!props.live) {
    orders.value = []
    return
  }
  loading.value = true
  error.value = ''
  try {
    orders.value = await maintenanceOrdersApi.list(filters.value)
    if (selectedOrder.value && !orders.value.some((order) => order.id === selectedOrder.value?.id)) {
      selectedOrder.value = null
    }
  } catch (err) {
    error.value = (err as Error).message || '维修工单加载失败。'
  } finally {
    loading.value = false
  }
}

async function openOrder(order: MaintenanceOrder) {
  selectedOrder.value = order
  error.value = ''
  try {
    selectedOrder.value = await maintenanceOrdersApi.get(order.id)
  } catch (err) {
    error.value = (err as Error).message || '维修记录加载失败。'
  }
}

function choosePhoto(event: Event) {
  const input = event.target as HTMLInputElement
  photo.value = input.files?.[0] ?? null
}

async function createOrder() {
  if (!assetId.value || !description.value.trim() || !discoveredAt.value || !assignee.value) return
  saving.value = true
  error.value = ''
  try {
    const created = await maintenanceOrdersApi.create({
      asset_id: assetId.value,
      description: description.value.trim(),
      discovered_at: discoveredAt.value,
      assignee: assignee.value,
      photo: photo.value,
    }, props.actor, props.role)
    description.value = ''
    photo.value = null
    discoveredAt.value = localDateTime()
    showCreateForm.value = false
    notice.value = `已创建维修工单 ${created.order_no}`
    await loadOrders()
    await openOrder(created)
  } catch (err) {
    error.value = (err as Error).message || '报修提交失败。'
  } finally {
    saving.value = false
  }
}

async function acceptOrder(order: MaintenanceOrder) {
  selectedOrder.value = order
  await runOrderAction(() => maintenanceOrdersApi.accept(order.id, props.actor, props.role), '已接单。')
}

async function addRecord() {
  if (!selectedOrder.value || !recordNote.value.trim()) return
  const note = recordNote.value.trim()
  await runOrderAction(
    () => maintenanceOrdersApi.addRecord(selectedOrder.value!.id, note, props.actor, props.role),
    '处理记录已保存。',
  )
  recordNote.value = ''
}

async function completeOrder() {
  if (!selectedOrder.value || assetStatus.value === '' || actualCost.value === '') return
  const cost = Number(actualCost.value)
  if (!Number.isFinite(cost) || cost < 0) {
    error.value = '请输入有效的实际费用。'
    return
  }
  await runOrderAction(
    () => maintenanceOrdersApi.complete(
      selectedOrder.value!.id,
      {
        actual_cost_cents: Math.round(cost * 100),
        asset_status: assetStatus.value as EquipmentCondition,
        note: completionNote.value.trim(),
      },
      props.actor,
      props.role,
    ),
    '维修已结单。',
  )
  completionNote.value = ''
  actualCost.value = ''
  assetStatus.value = ''
}

async function runOrderAction(action: () => Promise<MaintenanceOrder>, message: string) {
  if (!selectedOrder.value) return
  saving.value = true
  error.value = ''
  try {
    selectedOrder.value = await action()
    notice.value = message
    await loadOrders()
  } catch (err) {
    error.value = (err as Error).message || '维修工单更新失败。'
  } finally {
    saving.value = false
  }
}

function statusLabel(status: MaintenanceStatus): string {
  return statusOptions.find((option) => option.value === status)?.label ?? status
}

function memberLabel(value: string): string {
  return memberOptions.find((member) => member.value === value)?.label ?? value
}

function dateLabel(value: string | null | undefined): string {
  return value ? value.replace('T', ' ').slice(0, 16) : '—'
}

function exportUrl(): string {
  return maintenanceOrdersApi.exportUrl(filters.value)
}
</script>

<template>
  <section class="panel maintenance-center">
    <div class="section-header">
      <div>
        <h2>设备报修与维修记录</h2>
        <p class="muted-text">按房间、处理人和状态查看维修进度。维修记录会保留在对应设备详情。</p>
        <p class="maintenance-help">流程：待处理 → 处理中 → 已完成。由指定处理人接单；处理中可由处理人、管理员或主管补充记录并结单。结单需填写实际费用并明确选择维修后设备状态。</p>
      </div>
      <div class="maintenance-heading-actions">
        <a v-if="live" class="btn btn-outline" :href="exportUrl()">下载筛选结果 CSV</a>
        <button class="btn btn-primary" type="button" :disabled="!live || role === 'auditor'" @click="showCreateForm = !showCreateForm">
          {{ showCreateForm ? '收起报修表单' : '登记报修' }}
        </button>
      </div>
    </div>

    <p v-if="!live" class="empty-tip">连接资产服务后可登记报修并跟踪处理进度。</p>
    <p v-if="error" class="checkout-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="maintenance-notice" role="status">{{ notice }}</p>

    <form v-if="showCreateForm && live" class="maintenance-create-form" @submit.prevent="createOrder">
      <label>
        设备
        <select v-model="assetId" class="input-text" required>
          <option value="" disabled>选择设备</option>
          <option v-for="asset in assets" :key="asset.asset_id" :value="asset.asset_id">
            {{ asset.asset_id }} · {{ asset.name }}{{ asset.assigned_room_code ? ` · ${asset.assigned_room_code}` : '' }}
          </option>
        </select>
      </label>
      <label>
        故障发现时间
        <input v-model="discoveredAt" class="input-text" type="datetime-local" required>
      </label>
      <label>
        处理人
        <select v-model="assignee" class="input-text" required>
          <option v-for="member in memberOptions" :key="member.value" :value="member.value">{{ member.label }}</option>
        </select>
      </label>
      <label class="maintenance-full-width">
        故障描述
        <textarea v-model="description" class="input-text" rows="3" maxlength="2000" required placeholder="描述故障现象和出现条件"></textarea>
      </label>
      <label class="maintenance-full-width">
        故障照片
        <input class="input-text" type="file" accept="image/*" @change="choosePhoto">
      </label>
      <div v-if="selectedAsset" class="maintenance-asset-location maintenance-full-width">
        {{ selectedAsset.name }} · {{ selectedAsset.assigned_room_code || '未分配房间' }}
      </div>
      <button class="btn btn-primary maintenance-full-width" type="submit" :disabled="saving || !assets.length || role === 'auditor'">
        {{ saving ? '正在提交…' : '提交报修' }}
      </button>
    </form>

    <div class="maintenance-filters">
      <label>
        房间
        <select v-model="roomFilterId" class="input-text" aria-label="按房间筛选维修工单">
          <option :value="null">全部房间</option>
          <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.room_code }} · {{ room.room_name }}</option>
        </select>
      </label>
      <label>
        处理人
        <select v-model="assigneeFilter" class="input-text" aria-label="按处理人筛选维修工单">
          <option value="">全部处理人</option>
          <option v-for="member in memberOptions" :key="member.value" :value="member.value">{{ member.label }}</option>
        </select>
      </label>
      <label>
        状态
        <select v-model="statusFilter" class="input-text" aria-label="按状态筛选维修工单">
          <option v-for="option in statusOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
      </label>
    </div>

    <div v-if="loading" class="empty-tip">正在加载维修工单…</div>
    <div v-else-if="!orders.length" class="empty-tip">当前筛选下暂无维修工单。</div>
    <div v-else class="maintenance-orders-list">
      <article v-for="order in orders" :key="order.id" class="maintenance-order-card" :class="{ selected: selectedOrder?.id === order.id }">
        <div class="maintenance-order-summary">
          <div>
            <div class="maintenance-order-title">
              <strong>{{ order.order_no }}</strong>
              <span class="maintenance-status" :class="`status-${order.status}`">{{ statusLabel(order.status) }}</span>
            </div>
            <p>{{ order.asset_id }} · {{ order.asset_name || '设备' }} · {{ order.room_code || '未分配房间' }}</p>
            <p>{{ order.description }}</p>
            <div class="muted-text">处理人 {{ memberLabel(order.assignee) }} · 发现于 {{ dateLabel(order.discovered_at) }}</div>
          </div>
          <button class="btn btn-outline btn-xs" type="button" @click="openOrder(order)">查看处理记录</button>
        </div>
        <div v-if="selectedOrder?.id === order.id" class="maintenance-order-detail">
          <div class="maintenance-detail-links">
            <a :href="`/assets/${encodeURIComponent(order.asset_id)}`">打开设备详情</a>
            <span>设备状态 {{ order.asset_status_label }}</span>
            <span v-if="order.actual_cost_cents !== null">实际费用 ¥{{ (order.actual_cost_cents / 100).toFixed(2) }}</span>
          </div>
          <div v-if="order.photos.length" class="maintenance-photos">
            <a v-for="item in order.photos" :key="item.id" :href="maintenanceOrdersApi.photoUrl(item.url)" target="_blank" rel="noopener">
              <img :src="maintenanceOrdersApi.photoUrl(item.url)" :alt="item.file_name">
            </a>
          </div>
          <ol v-if="order.records?.length" class="maintenance-record-list">
            <li v-for="record in order.records" :key="record.id">
              <strong>{{ record.action }}</strong> · {{ record.actor }} · {{ dateLabel(record.created_at) }}
              <p v-if="record.note">{{ record.note }}</p>
            </li>
          </ol>

          <div v-if="order.status === 'pending'" class="maintenance-actions">
            <button class="btn btn-primary" type="button" :disabled="saving || role === 'auditor'" @click="acceptOrder(order)">接单</button>
            <span v-if="actor !== order.assignee" class="muted-text">切换到 {{ memberLabel(order.assignee) }} 后接单</span>
          </div>
          <template v-else-if="order.status === 'in_progress' && canHandleSelected">
            <form class="maintenance-action-form" @submit.prevent="addRecord">
              <label>
                补充处理记录
                <textarea v-model="recordNote" class="input-text" rows="2" maxlength="2000" placeholder="记录检查结果、维修步骤或更换部件"></textarea>
              </label>
              <button class="btn btn-outline" type="submit" :disabled="saving || !recordNote.trim()">保存记录</button>
            </form>
            <form class="maintenance-action-form maintenance-complete-form" @submit.prevent="completeOrder">
              <label>
                实际费用（元）
                <input v-model="actualCost" class="input-text" type="number" min="0" step="0.01" required>
              </label>
              <label>
                维修后设备状态
                <select v-model="assetStatus" class="input-text" required>
                  <option value="" disabled>请选择设备当前状态</option>
                  <option v-for="option in conditionOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
                </select>
              </label>
              <label class="maintenance-full-width">
                完成说明
                <textarea v-model="completionNote" class="input-text" rows="2" maxlength="2000" placeholder="补充维修结果"></textarea>
              </label>
              <button class="btn btn-accent maintenance-full-width" type="submit" :disabled="saving || actualCost === '' || assetStatus === ''">完成维修并结单</button>
            </form>
          </template>
          <p v-else-if="order.status === 'in_progress'" class="muted-text">由 {{ memberLabel(order.assignee) }} 或管理者补充记录并结单。</p>
        </div>
      </article>
    </div>
  </section>
</template>

<style scoped>
.maintenance-heading-actions,
.maintenance-order-title,
.maintenance-detail-links,
.maintenance-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.maintenance-create-form,
.maintenance-action-form {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-top: 16px;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: #f8fafc;
}

.maintenance-create-form label,
.maintenance-filters label,
.maintenance-action-form label {
  display: grid;
  gap: 6px;
  color: var(--muted);
  font-size: 12px;
  font-weight: 600;
}

.maintenance-full-width {
  grid-column: 1 / -1;
}

.maintenance-asset-location,
.maintenance-notice {
  color: var(--muted);
  font-size: 13px;
}

.maintenance-help {
  max-width: 850px;
  margin: 8px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
}

.maintenance-notice {
  color: #176b53;
}

.maintenance-filters {
  display: grid;
  grid-template-columns: repeat(3, minmax(150px, 1fr));
  gap: 12px;
  margin: 18px 0;
}

.maintenance-orders-list {
  display: grid;
  gap: 10px;
}

.maintenance-order-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  background: #fff;
}

.maintenance-order-card.selected {
  border-color: #7aa9ed;
}

.maintenance-order-summary {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  padding: 14px 16px;
}

.maintenance-order-summary p {
  margin: 6px 0;
}

.maintenance-status {
  padding: 4px 9px;
  border-radius: 999px;
  color: #815b14;
  background: #fff4d9;
  font-size: 11px;
  font-weight: 700;
}

.maintenance-status.status-in_progress {
  color: #1559a4;
  background: #e6f1ff;
}

.maintenance-status.status-completed {
  color: #1d6b4f;
  background: #e7f6ef;
}

.maintenance-order-detail {
  padding: 14px 16px;
  border-top: 1px solid var(--border);
  background: #f8fafc;
}

.maintenance-detail-links a {
  color: var(--primary);
  font-weight: 650;
}

.maintenance-photos {
  display: flex;
  gap: 8px;
  margin-top: 12px;
}

.maintenance-photos img {
  width: 76px;
  height: 76px;
  border-radius: 8px;
  object-fit: cover;
}

.maintenance-record-list {
  display: grid;
  gap: 8px;
  padding-left: 20px;
}

.maintenance-record-list p {
  margin: 4px 0;
}

.maintenance-complete-form {
  margin-top: 10px;
  background: #fff;
}

@media (max-width: 760px) {
  .maintenance-create-form,
  .maintenance-action-form,
  .maintenance-filters {
    grid-template-columns: 1fr;
  }

  .maintenance-full-width {
    grid-column: auto;
  }

  .maintenance-order-summary {
    flex-direction: column;
  }
}
</style>
