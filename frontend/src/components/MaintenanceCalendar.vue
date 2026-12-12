<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import { maintenanceCalendarApi } from '../services/maintenanceCalendarApi'
import type {
  MaintenanceCalendarStatusFilter,
  MaintenanceDueStatus,
  MaintenanceDueStatusFilter,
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
const fromDate = ref('')
const toDate = ref(monthFromNow)
const roomFilterId = ref<number | null>(props.initialRoomId ?? null)
const statusFilter = ref<MaintenanceCalendarStatusFilter>('scheduled')
const assetTypeFilter = ref('')
const dueStatusFilter = ref<MaintenanceDueStatusFilter>('all')
const showForm = ref(Boolean(props.initialAssetId))
const assetId = ref(props.initialAssetId ?? '')
const dueDate = ref(addDays(today, 7))
const task = ref('')
const assignee = ref('')
const intervalDays = ref(30)
const lastMaintainedOn = ref('')
const maintenanceNote = ref('')
const editingId = ref<number | null>(null)
const completingPlan = ref<MaintenanceSchedule | null>(null)
const completionNote = ref('')
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const notice = ref('')

const detailMode = computed(() => Boolean(props.initialAssetId))
const canEdit = computed(() => props.canManage)
const visiblePlans = computed(() => [...plans.value].sort((a, b) =>
  a.due_date.localeCompare(b.due_date) || a.id - b.id,
))
const assetTypeOptions = computed(() => [...new Set([
  ...assets.value.map((asset) => asset.asset_type),
  ...plans.value.map((plan) => plan.asset_type),
].filter(Boolean))].sort((left, right) => left.localeCompare(right, 'zh-CN')))

watch(() => [
  props.live,
  fromDate.value,
  toDate.value,
  roomFilterId.value,
  statusFilter.value,
  assetTypeFilter.value,
  dueStatusFilter.value,
  props.initialAssetId,
] as const,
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
      plans.value = await maintenanceCalendarApi.list(currentFilters())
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
  intervalDays.value = 30
  lastMaintainedOn.value = ''
  maintenanceNote.value = ''
  showForm.value = false
}

function beginEdit(plan: MaintenanceSchedule) {
  editingId.value = plan.id
  assetId.value = plan.asset_id
  dueDate.value = datePart(plan.due_date)
  task.value = plan.task
  assignee.value = plan.assignee
  intervalDays.value = plan.interval_days
  lastMaintainedOn.value = plan.last_maintained_on ? datePart(plan.last_maintained_on) : ''
  maintenanceNote.value = plan.maintenance_note
  completingPlan.value = null
  showForm.value = true
  error.value = ''
  notice.value = ''
}

async function savePlan() {
  if (!canEdit.value || saving.value || !assetId.value.trim() || !dueDate.value || !task.value.trim() || !assignee.value.trim() || !Number.isInteger(intervalDays.value) || intervalDays.value < 1) return
  saving.value = true
  error.value = ''
  notice.value = ''
  const payload: MaintenanceScheduleInput = {
    asset_id: assetId.value.trim(),
    task: task.value.trim(),
    assignee: assignee.value.trim(),
    interval_days: intervalDays.value,
    last_maintained_on: lastMaintainedOn.value || null,
    maintenance_note: maintenanceNote.value.trim(),
    due_date: dueDate.value,
  }
  try {
    if (editingId.value !== null) {
      const { asset_id: _assetId, ...editable } = payload
      await maintenanceCalendarApi.update(editingId.value, editable)
      notice.value = '保养计划已更新。'
    } else {
      await maintenanceCalendarApi.create(payload)
      notice.value = '保养计划已创建。'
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
  completionNote.value = ''
  error.value = ''
  notice.value = ''
}

async function completePlan() {
  const plan = completingPlan.value
  if (!plan || saving.value) return
  saving.value = true
  error.value = ''
  notice.value = ''
  try {
    await maintenanceCalendarApi.complete(plan.id, { completion_note: completionNote.value.trim() })
    completingPlan.value = null
    statusFilter.value = 'all'
    notice.value = `本次保养已完成，后端将按 ${plan.interval_days} 天周期生成下一计划。`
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

function dueStatus(plan: MaintenanceSchedule): MaintenanceDueStatus | 'normal' | 'completed' {
  if (plan.status === 'completed') return 'completed'
  if (plan.due_status) return plan.due_status
  if (datePart(plan.due_date) < today) return 'overdue'
  if (datePart(plan.due_date) <= addDays(today, 30)) return 'upcoming'
  return 'normal'
}

function dueStatusLabel(plan: MaintenanceSchedule): string {
  const status = dueStatus(plan)
  if (status === 'overdue') return '已逾期'
  if (status === 'upcoming') return '即将到期'
  if (status === 'completed') return '已完成'
  return '未到期'
}

function currentFilters() {
  return {
    from_date: fromDate.value,
    to_date: toDate.value,
    room_id: roomFilterId.value,
    status: statusFilter.value,
    asset_type: assetTypeFilter.value,
    due_status: dueStatusFilter.value,
  }
}

function exportUrl(): string {
  return maintenanceCalendarApi.exportUrl(currentFilters())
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
        <h3 id="maintenance-calendar-title">设备保养计划</h3>
        <p v-if="detailMode" class="maintenance-subtitle">查看并维护此设备的保养计划</p>
        <p v-else class="maintenance-subtitle">按空间、设备类别和到期状态查看保养计划</p>
      </div>
      <div class="maintenance-heading-actions">
        <a v-if="live && !detailMode" class="btn btn-outline" :href="exportUrl()" data-testid="maintenance-calendar-export">导出清单</a>
        <button
          v-if="canEdit"
          class="btn btn-primary"
          type="button"
          :disabled="!live"
          @click="showForm = !showForm; editingId = null"
        >
          {{ showForm && editingId === null ? '收起表单' : '新增保养计划' }}
        </button>
      </div>
    </div>

    <details v-if="!detailMode" class="maintenance-help">
      <summary>保养计划使用帮助</summary>
      <ol>
        <li>点击“新增保养计划”，选择设备并填写下次保养日期、周期、保养事项和负责人。</li>
        <li>组合日期、空间、设备类别、到期状态和计划状态筛选；选择“已逾期”可查看逾期计划。</li>
        <li>完成保养后点击“标记完成”并填写说明，系统会保留历史并按周期生成下一计划。</li>
        <li>点击“导出清单”可下载与当前筛选条件一致的 CSV 清单。</li>
      </ol>
    </details>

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
      <label class="maintenance-field">
        <span>保养周期（天）</span>
        <input v-model.number="intervalDays" class="input-text" type="number" min="1" step="1" required>
      </label>
      <label class="maintenance-field">
        <span>上次保养日期</span>
        <input v-model="lastMaintainedOn" class="input-text" type="date">
      </label>
      <label class="maintenance-field maintenance-wide">
        <span>保养说明</span>
        <textarea v-model="maintenanceNote" class="input-text" rows="3" maxlength="2000" placeholder="记录保养内容、检查项目或注意事项"></textarea>
      </label>
      <div class="maintenance-form-actions maintenance-wide">
        <button class="btn btn-primary" type="submit" :disabled="saving || !dueDate || intervalDays < 1 || (!detailMode && !assetId)">
          {{ saving ? '保存中…' : '保存计划' }}
        </button>
        <button class="btn btn-outline" type="button" :disabled="saving" @click="resetForm">取消</button>
      </div>
    </form>

    <div v-if="completingPlan" class="maintenance-complete-form" role="group" aria-label="完成保养">
      <strong>完成：{{ assetLabel(completingPlan) }} · {{ completingPlan.task }}</strong>
      <p>提交后后端将按完成日期和 {{ completingPlan.interval_days }} 天周期自动创建下一计划，并沿用保养事项与负责人。</p>
      <label class="maintenance-field maintenance-wide">
        <span>本次完成说明</span>
        <textarea v-model="completionNote" class="input-text" rows="3" maxlength="2000" placeholder="记录本次保养结果、发现的问题或后续注意事项"></textarea>
      </label>
      <div class="maintenance-form-actions maintenance-wide">
        <button class="btn btn-accent" type="button" :disabled="saving" @click="completePlan">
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
        <span>设备类别</span>
        <select v-model="assetTypeFilter" class="input-select">
          <option value="">全部类别</option>
          <option v-for="assetType in assetTypeOptions" :key="assetType" :value="assetType">{{ assetType }}</option>
        </select>
      </label>
      <label>
        <span>到期状态</span>
        <select v-model="dueStatusFilter" class="input-select">
          <option value="all">全部</option>
          <option value="overdue">已逾期</option>
          <option value="upcoming">即将到期</option>
        </select>
      </label>
      <label>
        <span>计划状态</span>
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
            <th>下次保养日期</th>
            <th>设备</th>
            <th>设备类别</th>
            <th>空间</th>
            <th>保养事项</th>
            <th>负责人</th>
            <th>保养周期</th>
            <th>上次保养</th>
            <th>维护说明</th>
            <th>到期状态</th>
            <th>计划状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="plan in visiblePlans" :key="plan.id" :data-testid="`maintenance-plan-row-${plan.id}`">
            <td>{{ formatDate(plan.due_date) }}</td>
            <td><a :href="maintenanceCalendarApi.assetUrl(plan.asset_id)">{{ assetLabel(plan) }}</a></td>
            <td>{{ plan.asset_type || '—' }}</td>
            <td>{{ roomLabel(plan) }}</td>
            <td>{{ plan.task }}</td>
            <td>{{ plan.assignee }}</td>
            <td>{{ plan.interval_days }} 天</td>
            <td>{{ plan.last_maintained_on ? formatDate(plan.last_maintained_on) : '—' }}</td>
            <td class="maintenance-note-cell">
              <span v-if="plan.status === 'completed' && plan.completion_note">完成说明：{{ plan.completion_note }}</span>
              <span v-else>{{ plan.maintenance_note || '—' }}</span>
            </td>
            <td><span class="maintenance-due-status" :class="`due-${dueStatus(plan)}`">{{ dueStatusLabel(plan) }}</span></td>
            <td>{{ plan.status === 'completed' ? '已完成' : '待保养' }}</td>
            <td class="maintenance-row-actions">
              <a class="btn btn-outline btn-xs" :href="maintenanceCalendarApi.assetUrl(plan.asset_id)">查看资产</a>
              <button v-if="canEdit && plan.status === 'scheduled'" class="btn btn-outline btn-xs" type="button" @click="beginEdit(plan)">编辑计划</button>
              <button v-if="canEdit && plan.status === 'scheduled'" class="btn btn-accent btn-xs" type="button" @click="beginComplete(plan)">标记完成</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="live" class="empty-tip">{{ detailMode ? '此设备还没有保养计划。' : '当前筛选条件下没有保养计划。' }}</p>
  </section>
</template>

<style scoped>
.maintenance-calendar { display: flex; flex-direction: column; gap: 12px; }
.maintenance-heading-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.maintenance-subtitle { margin: 3px 0 0; color: var(--muted); font-size: 12.5px; }
.maintenance-help { padding: 10px 12px; border: 1px solid var(--border); border-radius: 10px; background: #fff; color: var(--muted); font-size: 12.5px; }
.maintenance-help summary { color: var(--text); cursor: pointer; font-weight: 600; }
.maintenance-help ol { display: grid; gap: 5px; margin: 9px 0 0; padding-left: 20px; }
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
.maintenance-note-cell { min-width: 180px; white-space: pre-wrap; }
.maintenance-due-status { display: inline-flex; padding: 3px 8px; border-radius: 999px; background: #f1f5f9; color: #475569; font-size: 11px; font-weight: 700; white-space: nowrap; }
.maintenance-due-status.due-overdue { background: #fee2e2; color: #b91c1c; }
.maintenance-due-status.due-upcoming { background: #fef3c7; color: #92400e; }
.maintenance-due-status.due-completed { background: #dcfce7; color: #166534; }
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
