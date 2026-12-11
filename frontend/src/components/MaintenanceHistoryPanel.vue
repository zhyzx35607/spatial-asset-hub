<script setup lang="ts">
import { ref, watch } from 'vue'
import { maintenanceHistoryApi } from '../services/maintenanceHistoryApi'
import type { MaintenanceHistoryPayload, MaintenanceHistoryRecord } from '../types/maintenanceHistory'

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
const faultDescription = ref('')
const maintenanceDate = ref(today())
const resolution = ref('')
const cost = ref('0.00')

watch(() => [props.assetId, props.live] as const, () => {
  resetForm()
  notice.value = ''
  void loadRecords()
}, { immediate: true })

function today(): string {
  const date = new Date()
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

function resetForm() {
  editingId.value = null
  faultDescription.value = ''
  maintenanceDate.value = today()
  resolution.value = ''
  cost.value = '0.00'
}

async function loadRecords() {
  records.value = []
  error.value = ''
  if (!props.live) return
  loading.value = true
  const assetId = props.assetId
  try {
    const result = await maintenanceHistoryApi.list(assetId)
    if (props.assetId === assetId) records.value = result
  } catch (cause) {
    if (props.assetId === assetId) error.value = `维修历史加载失败：${(cause as Error).message || '请稍后重试。'}`
  } finally {
    if (props.assetId === assetId) loading.value = false
  }
}

function editRecord(record: MaintenanceHistoryRecord) {
  editingId.value = record.id
  faultDescription.value = record.fault_description
  maintenanceDate.value = record.maintenance_date
  resolution.value = record.resolution
  cost.value = record.cost.toFixed(2)
  notice.value = ''
}

async function saveRecord() {
  const fault = faultDescription.value.trim()
  const result = resolution.value.trim()
  const amount = Number(cost.value)
  if (!fault || !result || !maintenanceDate.value || !Number.isFinite(amount) || amount < 0) return

  const payload: MaintenanceHistoryPayload = {
    fault_description: fault,
    maintenance_date: maintenanceDate.value,
    resolution: result,
    cost: amount,
  }
  saving.value = true
  error.value = ''
  notice.value = ''
  try {
    if (editingId.value === null) {
      await maintenanceHistoryApi.create(props.assetId, payload)
      notice.value = '维修记录已保存。'
    } else {
      await maintenanceHistoryApi.update(props.assetId, editingId.value, payload)
      notice.value = '维修记录已更新。'
    }
    resetForm()
    await loadRecords()
  } catch (cause) {
    error.value = `维修记录保存失败：${(cause as Error).message || '请稍后重试。'}`
  } finally {
    saving.value = false
  }
}

function dateLabel(value: string): string {
  return value.slice(0, 10)
}
</script>

<template>
  <section class="maintenance-history" aria-labelledby="maintenance-history-title">
    <div class="maintenance-history-heading">
      <div>
        <h5 id="maintenance-history-title">维修历史</h5>
        <p class="muted-text">按维修日期查看设备故障与处理结果。</p>
      </div>
      <button v-if="live" class="btn btn-outline btn-xs" type="button" :disabled="loading" @click="loadRecords">刷新</button>
    </div>

    <p v-if="!live" class="muted-text">连接实时后台后可查看维修历史。</p>
    <p v-if="loading" class="muted-text">正在加载维修历史…</p>
    <p v-if="error" class="maintenance-history-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="maintenance-history-notice" role="status">{{ notice }}</p>

    <form v-if="live && canManage" class="maintenance-history-form" @submit.prevent="saveRecord">
      <h6>{{ editingId === null ? '新增维修记录' : '编辑维修记录' }}</h6>
      <label>
        故障描述
        <textarea v-model="faultDescription" class="input-text" rows="2" maxlength="2000" required placeholder="记录设备出现的问题" />
      </label>
      <div class="maintenance-history-fields">
        <label>维修日期<input v-model="maintenanceDate" class="input-text" type="date" required></label>
        <label>维修费用（元）<input v-model="cost" class="input-text" type="number" min="0" step="0.01" required></label>
      </div>
      <label>
        处理内容
        <textarea v-model="resolution" class="input-text" rows="2" maxlength="4000" required placeholder="记录维修措施及处理结果" />
      </label>
      <div class="maintenance-history-actions">
        <button class="btn btn-primary" type="submit" :disabled="saving || !faultDescription.trim() || !resolution.trim()">{{ saving ? '正在保存…' : editingId === null ? '保存维修记录' : '保存修改' }}</button>
        <button v-if="editingId !== null" class="btn btn-outline" type="button" :disabled="saving" @click="resetForm">取消编辑</button>
      </div>
    </form>

    <p v-if="!loading && !error && live && !records.length" class="muted-text">暂无维修记录。</p>
    <ol v-else-if="records.length" class="maintenance-history-timeline">
      <li v-for="record in records" :key="record.id">
        <div class="maintenance-record-heading">
          <strong>{{ dateLabel(record.maintenance_date) }}</strong>
          <span>{{ record.cost_display }}</span>
        </div>
        <p><strong>故障：</strong>{{ record.fault_description }}</p>
        <p><strong>处理：</strong>{{ record.resolution }}</p>
        <div class="maintenance-record-footer">
          <span>记录人：{{ record.created_by }}</span>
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
  .maintenance-history-fields { grid-template-columns: 1fr; }
}
</style>
