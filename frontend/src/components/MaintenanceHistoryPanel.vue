<script setup lang="ts">
import { ref, watch } from 'vue'
import { maintenanceHistoryApi } from '../services/maintenanceHistoryApi'
import type { MaintenanceHistoryPayload, MaintenanceHistoryRecord, MaintenanceType } from '../types/maintenanceHistory'

const props = defineProps<{
  assetId: string
  live: boolean
  canManage: boolean
}>()

const records = ref<MaintenanceHistoryRecord[]>([])
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const editingId = ref<number | null>(null)
const maintenanceType = ref<MaintenanceType>('repair')
const faultDescription = ref('')
const maintenanceDate = ref(today())
const resolution = ref('')
const cost = ref('0.00')
const handledBy = ref('')
const maintenanceTypeFilter = ref<MaintenanceType | ''>('')
const startDateFilter = ref('')
const endDateFilter = ref('')
let loadSequence = 0

watch(
  () => [props.assetId, props.live, maintenanceTypeFilter.value, startDateFilter.value, endDateFilter.value] as const,
  (current, previous) => {
    if (previous && (current[0] !== previous[0] || current[1] !== previous[1])) {
      resetForm()
      notice.value = ''
    }
    void loadRecords()
  },
  { immediate: true },
)

function today(): string {
  const date = new Date()
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

function resetForm() {
  editingId.value = null
  maintenanceType.value = 'repair'
  faultDescription.value = ''
  maintenanceDate.value = today()
  resolution.value = ''
  cost.value = '0.00'
  handledBy.value = ''
}

async function loadRecords() {
  const sequence = ++loadSequence
  records.value = []
  error.value = ''
  if (!props.live) {
    loading.value = false
    return
  }
  if (startDateFilter.value && endDateFilter.value && startDateFilter.value > endDateFilter.value) {
    error.value = '结束日期不能早于开始日期。'
    loading.value = false
    return
  }
  loading.value = true
  const assetId = props.assetId
  try {
    const result = await maintenanceHistoryApi.list(assetId, {
      maintenance_type: maintenanceTypeFilter.value,
      start_date: startDateFilter.value,
      end_date: endDateFilter.value,
    })
    if (sequence === loadSequence && props.assetId === assetId) records.value = result
  } catch (cause) {
    if (sequence === loadSequence && props.assetId === assetId) error.value = `维护历史加载失败：${(cause as Error).message || '请稍后重试。'}`
  } finally {
    if (sequence === loadSequence && props.assetId === assetId) loading.value = false
  }
}

function editRecord(record: MaintenanceHistoryRecord) {
  editingId.value = record.id
  maintenanceType.value = record.maintenance_type
  faultDescription.value = record.fault_description
  maintenanceDate.value = record.maintenance_date
  resolution.value = record.resolution
  cost.value = record.cost.toFixed(2)
  handledBy.value = record.handled_by
  notice.value = ''
}

async function saveRecord() {
  const fault = faultDescription.value.trim()
  const result = resolution.value.trim()
  const handler = handledBy.value.trim()
  const amount = Number(cost.value)
  if (!fault || !result || !handler || !maintenanceDate.value || !Number.isFinite(amount) || amount < 0) return

  const payload: MaintenanceHistoryPayload = {
    maintenance_type: maintenanceType.value,
    fault_description: fault,
    maintenance_date: maintenanceDate.value,
    resolution: result,
    cost: amount,
    handled_by: handler,
  }
  saving.value = true
  error.value = ''
  notice.value = ''
  try {
    if (editingId.value === null) {
      await maintenanceHistoryApi.create(props.assetId, payload)
      notice.value = '维护记录已保存。'
    } else {
      await maintenanceHistoryApi.update(props.assetId, editingId.value, payload)
      notice.value = '维护记录已更新。'
    }
    resetForm()
    await loadRecords()
  } catch (cause) {
    error.value = `维护记录保存失败：${(cause as Error).message || '请稍后重试。'}`
  } finally {
    saving.value = false
  }
}

function dateLabel(value: string): string {
  return value.slice(0, 10)
}

function maintenanceTypeLabel(value: MaintenanceType): string {
  return { repair: '维修', inspection: '检查', replacement: '更换部件' }[value]
}
</script>

<template>
  <section class="maintenance-history" aria-labelledby="maintenance-history-title">
    <div class="maintenance-history-heading">
      <div>
        <h5 id="maintenance-history-title">维护历史</h5>
        <p class="muted-text">按日期和维护类型查看处理记录。</p>
      </div>
      <button v-if="live" class="btn btn-outline btn-xs" type="button" :disabled="loading" @click="loadRecords">刷新</button>
    </div>

    <p v-if="!live" class="muted-text">连接实时后台后可查看维护历史。</p>
    <p v-if="loading" class="muted-text">正在加载维护历史…</p>
    <p v-if="error" class="maintenance-history-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="maintenance-history-notice" role="status">{{ notice }}</p>

    <div v-if="live" class="maintenance-history-filters" aria-label="筛选维护历史">
      <label>维护类型
        <select v-model="maintenanceTypeFilter" class="input-text">
          <option value="">全部类型</option>
          <option value="repair">维修</option>
          <option value="inspection">检查</option>
          <option value="replacement">更换部件</option>
        </select>
      </label>
      <label>开始日期<input v-model="startDateFilter" class="input-text" type="date"></label>
      <label>结束日期<input v-model="endDateFilter" class="input-text" type="date"></label>
    </div>

    <form v-if="live && canManage" class="maintenance-history-form" @submit.prevent="saveRecord">
      <h6>{{ editingId === null ? '新增维护记录' : '编辑维护记录' }}</h6>
      <label>维护类型
        <select v-model="maintenanceType" class="input-text">
          <option value="repair">维修</option>
          <option value="inspection">检查</option>
          <option value="replacement">更换部件</option>
        </select>
      </label>
      <label>
        维护事项
        <textarea v-model="faultDescription" class="input-text" rows="2" maxlength="2000" required placeholder="记录故障、检查项目或更换部件" />
      </label>
      <div class="maintenance-history-fields">
        <label>维护日期<input v-model="maintenanceDate" class="input-text" type="date" required></label>
        <label>费用（元）<input v-model="cost" class="input-text" type="number" min="0" step="0.01" required></label>
      </div>
      <label>
        处理内容
        <textarea v-model="resolution" class="input-text" rows="2" maxlength="4000" required placeholder="记录处理措施及结果" />
      </label>
      <label>处理人<input v-model="handledBy" class="input-text" maxlength="120" required placeholder="填写实际处理人" /></label>
      <div class="maintenance-history-actions">
        <button class="btn btn-primary" type="submit" :disabled="saving || !faultDescription.trim() || !resolution.trim() || !handledBy.trim()">{{ saving ? '正在保存…' : editingId === null ? '保存维护记录' : '保存修改' }}</button>
        <button v-if="editingId !== null" class="btn btn-outline" type="button" :disabled="saving" @click="resetForm">取消编辑</button>
      </div>
    </form>

    <p v-if="!loading && !error && live && !records.length" class="muted-text">暂无符合条件的维护记录。</p>
    <ol v-else-if="records.length" class="maintenance-history-timeline">
      <li v-for="record in records" :key="record.id">
        <div class="maintenance-record-heading">
          <strong>{{ dateLabel(record.maintenance_date) }} · {{ maintenanceTypeLabel(record.maintenance_type) }}</strong>
          <span>{{ record.cost_display }}</span>
        </div>
        <p><strong>事项：</strong>{{ record.fault_description }}</p>
        <p><strong>处理：</strong>{{ record.resolution }}</p>
        <div class="maintenance-record-footer">
          <span>处理人：{{ record.handled_by }} · 登记人：{{ record.created_by }}</span>
          <button v-if="canManage" class="btn btn-outline btn-xs" type="button" @click="editRecord(record)">编辑</button>
        </div>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.maintenance-history {
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px solid var(--border, #dbe3ee);
}

.maintenance-history-heading,
.maintenance-record-heading,
.maintenance-record-footer,
.maintenance-history-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
}

.maintenance-history-heading h5,
.maintenance-history-form h6 {
  margin: 0 0 4px;
}

.maintenance-history-heading p {
  margin: 0;
}

.maintenance-history-filters {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin-top: 12px;
}

.maintenance-history-filters label {
  display: grid;
  gap: 5px;
  color: var(--muted);
  font-size: 12px;
  font-weight: 600;
}

.maintenance-history-filters .input-text {
  width: 100%;
  box-sizing: border-box;
}

.maintenance-history-form {
  display: grid;
  gap: 10px;
  max-width: 720px;
  margin: 14px 0;
  padding: 14px;
  border: 1px solid var(--border, #dbe3ee);
  border-radius: 8px;
  background: #fff;
}

.maintenance-history-form label {
  display: grid;
  gap: 5px;
  color: var(--muted);
  font-size: 12px;
  font-weight: 600;
}

.maintenance-history-form textarea {
  resize: vertical;
  font: inherit;
}

.maintenance-history-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.maintenance-history-fields .input-text {
  width: 100%;
  box-sizing: border-box;
}

.maintenance-history-actions {
  justify-content: flex-start;
}

.maintenance-history-timeline {
  display: grid;
  gap: 10px;
  margin: 12px 0 0;
  padding: 0 0 0 20px;
}

.maintenance-history-timeline li {
  padding: 12px;
  border: 1px solid var(--border, #dbe3ee);
  border-radius: 8px;
  background: #fff;
}

.maintenance-record-heading span {
  color: var(--primary);
  font-weight: 650;
}

.maintenance-history-timeline p {
  margin: 8px 0 0;
  white-space: pre-wrap;
}

.maintenance-record-footer {
  margin-top: 10px;
  color: var(--muted);
  font-size: 12px;
}

.maintenance-history-error,
.maintenance-history-notice {
  margin: 8px 0;
  padding: 8px 10px;
  border-radius: 6px;
  font-size: 13px;
}

.maintenance-history-error { color: #a12d35; background: #fff0f0; }
.maintenance-history-notice { color: #166534; background: #dcfce7; }

@media (max-width: 600px) {
  .maintenance-history-filters { grid-template-columns: 1fr; }
  .maintenance-history-fields { grid-template-columns: 1fr; }
}
</style>
