<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import { maintenanceCalendarApi } from '../services/maintenanceCalendarApi'
import type {
  MaintenanceCalendarStatusFilter,
  MaintenanceSchedule,
  MaintenanceScheduleInput,
} from '../types/maintenanceCalendar'
import type { EquipmentCheckoutAsset, Room } from '../types/spatial'

const props = defineProps<{
  live: boolean
  rooms: Room[]
  canManage: boolean
  initialAssetId?: string | null
  initialRoomId?: number | null
}>()

const today = localDate()
const monthFromNow = addDays(today, 30)
const plans = ref<MaintenanceSchedule[]>([])
const assets = ref<EquipmentCheckoutAsset[]>([])
const fromDate = ref(today)
const toDate = ref(monthFromNow)
const roomFilterId = ref<number | null>(props.initialRoomId ?? null)
const statusFilter = ref<MaintenanceCalendarStatusFilter>('scheduled')
const showForm = ref(Boolean(props.initialAssetId))
const assetId = ref(props.initialAssetId ?? '')
const dueDate = ref(addDays(today, 7))
const task = ref('')
const assignee = ref('')
const editingId = ref<number | null>(null)
const completingPlan = ref<MaintenanceSchedule | null>(null)
const nextDueDate = ref('')
const nextTask = ref('')
const nextAssignee = ref('')
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const notice = ref('')

const detailMode = computed(() => Boolean(props.initialAssetId))
const canEdit = computed(() => props.canManage)
const minNextDueDate = computed(() => {
  if (!completingPlan.value) return today
  const afterCurrentPlan = addDays(datePart(completingPlan.value.due_date), 1)
  return afterCurrentPlan > today ? afterCurrentPlan : today
})
const selectedAsset = computed(() => assets.value.find((asset) => asset.asset_id === assetId.value) ?? null)
const visiblePlans = computed(() => [...plans.value].sort((a, b) =>
  a.due_date.localeCompare(b.due_date) || a.id - b.id,
))

watch(() => [props.live, fromDate.value, toDate.value, roomFilterId.value, statusFilter.value, props.initialAssetId] as const,
  () => void loadPlans(), { immediate: true })

watch(() => props.live, (live) => {
  if (live) void loadAssets()
  else assets.value = []
}, { immediate: true })

watch(() => props.initialAssetId, (id) => {
  assetId.value = id ?? ''
  showForm.value = Boolean(id)
  editingId.value = null
  completingPlan.value = null
})

watch(() => props.initialRoomId, (id) => {
  roomFilterId.value = id ?? null
})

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

async function loadPlans() {
  if (!props.live) {
    plans.value = []
    return
  }
  loading.value = true
  error.value = ''
  try {
    if (props.initialAssetId) {
      const detail = await maintenanceCalendarApi.forAsset(props.initialAssetId)
      plans.value = detail.schedules
    } else {
      plans.value = await maintenanceCalendarApi.list({
        from_date: fromDate.value,
        to_date: toDate.value,
        room_id: roomFilterId.value,
        status: statusFilter.value,
      })
    }
  } catch (err) {
    error.value = (err as Error).message || '保养清单加载失败。'
  } finally {
    loading.value = false
  }
}

function resetForm() {
  editingId.value = null
  assetId.value = props.initialAssetId ?? ''
  dueDate.value = addDays(today, 7)
  task.value = ''
  assignee.value = ''
  showForm.value = false
}

function beginEdit(plan: MaintenanceSchedule) {
  editingId.value = plan.id
  assetId.value = plan.asset_id
  dueDate.value = datePart(plan.due_date)
  task.value = plan.task
  assignee.value = plan.assignee
  completingPlan.value = null
  showForm.value = true
  error.value = ''
  notice.value = ''
}

async function savePlan() {
  if (!canEdit.value || saving.value || !assetId.value.trim() || !dueDate.value || !task.value.trim() || !assignee.value.trim()) return
  saving.value = true
  error.value = ''
  notice.value = ''
  const payload: MaintenanceScheduleInput = {
    asset_id: assetId.value.trim(),
    due_date: dueDate.value,
    task: task.value.trim(),
    assignee: assignee.value.trim(),
  }
  try {
    if (editingId.value !== null) {
      const { asset_id: _assetId, ...editable } = payload
      await maintenanceCalendarApi.update(editingId.value, editable)
      notice.value = '保养安排已更新。'
    } else {
      await maintenanceCalendarApi.create(payload)
      notice.value = '保养安排已创建。'
    }
    showForm.value = false
    editingId.value = null
    await loadPlans()
  } catch (err) {
    error.value = (err as Error).message || '保养安排保存失败。'
  } finally {
    saving.value = false
  }
}

function beginComplete(plan: MaintenanceSchedule) {
  completingPlan.value = plan
  showForm.value = false
  editingId.value = null
  nextDueDate.value = ''
  nextTask.value = plan.task
  nextAssignee.value = plan.assignee
  error.value = ''
  notice.value = ''
}

async function completePlan() {
  const plan = completingPlan.value
  if (!plan || saving.value) return
  if (nextDueDate.value && (!nextTask.value.trim() || !nextAssignee.value.trim())) return
  saving.value = true
  error.value = ''
  notice.value = ''
  const nextSchedule = nextDueDate.value
    ? { due_date: nextDueDate.value, task: nextTask.value.trim(), assignee: nextAssignee.value.trim() }
    : null
  try {
    await maintenanceCalendarApi.complete(plan.id, nextSchedule)
    completingPlan.value = null
    statusFilter.value = 'all'
    if (nextSchedule) {
      if (nextSchedule.due_date > toDate.value) toDate.value = nextSchedule.due_date
      if (nextSchedule.due_date < fromDate.value) fromDate.value = nextSchedule.due_date
    }
    notice.value = nextSchedule ? '本次保养已完成，下一次安排已加入清单。' : '本次保养已完成。'
    await loadPlans()
  } catch (err) {
    error.value = (err as Error).message || '保养完成状态更新失败。'
  } finally {
    saving.value = false
  }
}

function assetLabel(plan: MaintenanceSchedule): string {
  return plan.asset_name ? `${plan.asset_name}（${plan.asset_id}）` : plan.asset_id
}

function roomLabel(plan: MaintenanceSchedule): string {
  const room = props.rooms.find((item) => item.id === plan.room_id)
  return plan.room_name || (room ? `${room.room_name}（${room.room_code}）` : '未分配空间')
}

function formatDate(value: string): string {
  const [year, month, day] = datePart(value).split('-')
  return `${year}年${Number(month)}月${Number(day)}日`
}

function localDate(): string {
  const now = new Date()
  const offset = now.getTimezoneOffset() * 60_000
  return new Date(now.getTime() - offset).toISOString().slice(0, 10)
}

function addDays(date: string, days: number): string {
  const value = new Date(`${date}T12:00:00`)
  value.setDate(value.getDate() + days)
  const offset = value.getTimezoneOffset() * 60_000
  return new Date(value.getTime() - offset).toISOString().slice(0, 10)
}

function datePart(value: string): string {
  return value.slice(0, 10)
}
</script>

<template>
  <section class="maintenance-calendar" aria-labelledby="maintenance-calendar-title">
    <div class="section-header">
      <div>
        <h3 id="maintenance-calendar-title">设备保养安排</h3>
        <p v-if="detailMode" class="maintenance-subtitle">查看并维护此设备的保养计划</p>
        <p v-else class="maintenance-subtitle">按计划日期和空间查看近期保养任务</p>
      </div>
      <button
        v-if="canEdit"
        class="btn btn-primary"
        type="button"
        :disabled="!live"
        @click="showForm = !showForm; editingId = null"
      >
        {{ showForm && editingId === null ? '收起表单' : '新增保养安排' }}
      </button>
    </div>

    <p v-if="!live" class="empty-tip">连接资产服务后可查看和维护保养安排。</p>
    <p v-if="error" class="checkout-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="maintenance-notice" role="status">{{ notice }}</p>

    <form v-if="showForm && canEdit" class="maintenance-form" data-testid="maintenance-create-form" @submit.prevent="savePlan">
      <label v-if="!detailMode" class="maintenance-field">
        <span>设备</span>
        <select v-model="assetId" class="input-select" required>
          <option value="">请选择设备</option>
          <option
            v-for="asset in assets"
            :key="asset.asset_id"
            :value="asset.asset_id"
          >
            {{ asset.name }}（{{ asset.asset_id }}）
          </option>
          <option v-if="assetId && !assets.some((asset) => asset.asset_id === assetId)" :value="assetId">
            {{ assetId }}
          </option>
        </select>
      </label>
      <p v-else class="maintenance-asset-context">设备：{{ assetId }}</p>
      <label class="maintenance-field">
        <span>下次保养日期</span>
        <input v-model="dueDate" class="input-text" type="date" required>
      </label>
      <label class="maintenance-field maintenance-wide">
        <span>保养事项</span>
        <input v-model="task" class="input-text" type="text" maxlength="500" placeholder="例如：清洁滤网并检查运行状态" required>
      </label>
      <label class="maintenance-field">
        <span>负责人</span>
        <input v-model="assignee" class="input-text" type="text" maxlength="120" placeholder="姓名或工号" required>
      </label>
      <div class="maintenance-form-actions maintenance-wide">
        <button class="btn btn-primary" type="submit" :disabled="saving || !dueDate || !task.trim() || !assignee.trim() || (!detailMode && !assetId)">
          {{ saving ? '保存中…' : '保存安排' }}
        </button>
        <button class="btn btn-outline" type="button" :disabled="saving" @click="resetForm">取消</button>
      </div>
    </form>

    <div v-if="completingPlan" class="maintenance-complete-form" role="group" aria-label="完成保养">
      <strong>完成：{{ assetLabel(completingPlan) }} · {{ completingPlan.task }}</strong>
      <p>如需安排下一次保养，请填写日期；留空则只完成本次任务。</p>
      <label class="maintenance-field">
        <span>下一次保养日期</span>
        <input v-model="nextDueDate" class="input-text" type="date" :min="minNextDueDate">
      </label>
      <label class="maintenance-field">
        <span>下一次保养事项</span>
        <input v-model="nextTask" class="input-text" type="text" maxlength="500" :disabled="!nextDueDate">
      </label>
      <label class="maintenance-field">
        <span>下一次负责人</span>
        <input v-model="nextAssignee" class="input-text" type="text" maxlength="120" :disabled="!nextDueDate">
      </label>
      <div class="maintenance-form-actions maintenance-wide">
        <button class="btn btn-accent" type="button" :disabled="saving || (Boolean(nextDueDate) && (!nextTask.trim() || !nextAssignee.trim()))" @click="completePlan">
          {{ saving ? '更新中…' : '确认完成' }}
        </button>
        <button class="btn btn-outline" type="button" :disabled="saving" @click="completingPlan = null">取消</button>
      </div>
    </div>

    <div v-if="!detailMode" class="maintenance-filters" aria-label="保养清单筛选">
      <label>
        <span>开始日期</span>
        <input v-model="fromDate" class="input-text" type="date" aria-label="开始日期">
      </label>
      <label>
        <span>结束日期</span>
        <input v-model="toDate" class="input-text" type="date" aria-label="结束日期">
      </label>
      <label>
        <span>空间</span>
        <select v-model.number="roomFilterId" class="input-select">
          <option :value="null">全部空间</option>
          <option v-for="room in rooms" :key="room.id" :value="room.id">
            {{ room.room_name }}（{{ room.room_code }}）
          </option>
        </select>
      </label>
      <label>
        <span>状态</span>
        <select v-model="statusFilter" class="input-select">
          <option value="scheduled">待保养</option>
          <option value="completed">已完成</option>
          <option value="all">全部状态</option>
        </select>
      </label>
    </div>

    <p v-if="loading" class="empty-tip">正在加载保养清单…</p>
    <div v-else-if="visiblePlans.length" class="table-wrap">
      <table class="data-table maintenance-table">
        <thead>
          <tr>
            <th>计划日期</th>
            <th>设备</th>
            <th>空间</th>
            <th>保养事项</th>
            <th>负责人</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="plan in visiblePlans" :key="plan.id" :data-testid="`maintenance-plan-row-${plan.id}`">
            <td>{{ formatDate(plan.due_date) }}</td>
            <td><a :href="maintenanceCalendarApi.assetUrl(plan.asset_id)">{{ assetLabel(plan) }}</a></td>
            <td>{{ roomLabel(plan) }}</td>
            <td>{{ plan.task }}</td>
            <td>{{ plan.assignee }}</td>
            <td>{{ plan.status === 'completed' ? '已完成' : '待保养' }}</td>
            <td class="maintenance-row-actions">
              <a class="btn btn-outline btn-xs" :href="maintenanceCalendarApi.assetUrl(plan.asset_id)">查看资产</a>
              <button v-if="canEdit && plan.status === 'scheduled'" class="btn btn-outline btn-xs" type="button" @click="beginEdit(plan)">编辑</button>
              <button v-if="canEdit && plan.status === 'scheduled'" class="btn btn-accent btn-xs" type="button" @click="beginComplete(plan)">标记完成</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="live" class="empty-tip">{{ detailMode ? '此设备还没有保养安排。' : '所选日期、空间和状态下没有保养任务。' }}</p>
  </section>
</template>

<style scoped>
.maintenance-calendar { display: flex; flex-direction: column; gap: 12px; }
.maintenance-subtitle { margin: 3px 0 0; color: var(--muted); font-size: 12.5px; }
.maintenance-form, .maintenance-complete-form { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; padding: 14px; border: 1px solid var(--border); border-radius: 10px; background: #f8fafc; }
.maintenance-complete-form { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.maintenance-complete-form > strong, .maintenance-complete-form > p { grid-column: 1 / -1; margin: 0; }
.maintenance-complete-form > p { color: var(--muted); font-size: 12.5px; }
.maintenance-field { display: flex; flex-direction: column; gap: 5px; font-size: 12.5px; font-weight: 600; }
.maintenance-field input, .maintenance-field select { width: 100%; }
.maintenance-wide { grid-column: 1 / -1; }
.maintenance-asset-context { align-self: center; margin: 0; font-size: 13px; }
.maintenance-form-actions { display: flex; justify-content: flex-end; gap: 8px; }
.maintenance-filters { display: flex; flex-wrap: wrap; gap: 10px; padding: 10px 12px; border: 1px solid var(--border); border-radius: 10px; background: #fff; }
.maintenance-filters label { display: flex; align-items: center; gap: 7px; color: var(--muted); font-size: 12.5px; }
.maintenance-row-actions { display: flex; align-items: center; gap: 5px; white-space: nowrap; }
.maintenance-row-actions a { text-decoration: none; }
.maintenance-notice { margin: 0; padding: 9px 12px; border-radius: 8px; background: #ecfdf5; color: #047857; font-size: 13px; }
@media (max-width: 800px) {
  .maintenance-form, .maintenance-complete-form { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .maintenance-table { min-width: 850px; }
}
@media (max-width: 560px) {
  .maintenance-form, .maintenance-complete-form { grid-template-columns: 1fr; }
  .maintenance-wide, .maintenance-complete-form > strong, .maintenance-complete-form > p { grid-column: auto; }
}
</style>
