<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { requestJson } from '../services/api'

const apiBase = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')

interface DepreciationReportItem {
  year: number
  room_id: number | null
  room_code: string | null
  room_name: string | null
  asset_type: string
  asset_count: number
  original_value: number
  annual_depreciation: number
  accumulated_depreciation: number
  net_book_value: number
}

interface DepreciationReport {
  as_of_date: string
  filters: {
    spaces: Array<{ room_id: number; room_code: string; room_name: string }>
    asset_types: string[]
    years: number[]
  }
  items: DepreciationReportItem[]
  totals: {
    asset_count: number
    original_value: number
    annual_depreciation: number
    accumulated_depreciation: number
    net_book_value: number
  }
}

const props = defineProps<{ live: boolean }>()

const roomId = ref('')
const assetType = ref('')
const year = ref(String(new Date().getFullYear()))
const report = ref<DepreciationReport | null>(null)
const reportYear = ref(year.value)
const exportPath = ref('')
const loading = ref(false)
const error = ref('')
let requestVersion = 0

const summaryCards = computed(() => {
  const totals = report.value?.totals
  if (!totals) return []
  return [
    { label: '设备数量', value: `${totals.asset_count} 台` },
    { label: '资产原值', value: moneyLabel(totals.original_value) },
    { label: '年度折旧', value: moneyLabel(totals.annual_depreciation) },
    { label: '累计折旧', value: moneyLabel(totals.accumulated_depreciation) },
    { label: '年末账面价值', value: moneyLabel(totals.net_book_value) },
  ]
})

watch(() => props.live, (live) => {
  if (live) void loadReport()
  else {
    requestVersion += 1
    report.value = null
    loading.value = false
    error.value = ''
  }
}, { immediate: true })

function moneyLabel(value: number) {
  return new Intl.NumberFormat('zh-CN', {
    style: 'currency',
    currency: 'CNY',
    maximumFractionDigits: 2,
  }).format(value)
}

function dateLabel(value: string) {
  return value ? value.slice(0, 10) : '—'
}

function reportPath(format: 'json' | 'csv') {
  const params = new URLSearchParams()
  if (roomId.value) params.set('room_id', roomId.value)
  if (assetType.value) params.set('asset_type', assetType.value)
  if (year.value) params.set('year', year.value)
  return `/api/reports/asset-depreciation.${format}?${params.toString()}`
}

function spaceLabel(roomCode: string | null, roomName: string | null) {
  if (!roomCode && !roomName) return '未分配空间'
  return [roomCode, roomName].filter(Boolean).join(' · ')
}

async function loadReport() {
  const version = ++requestVersion
  error.value = ''
  if (!props.live) {
    report.value = null
    loading.value = false
    return
  }
  loading.value = true
  const requestedYear = year.value
  const requestedExportPath = reportPath('csv')
  try {
    const result = await requestJson<DepreciationReport>(reportPath('json'))
    if (version === requestVersion) {
      report.value = result
      reportYear.value = requestedYear
      exportPath.value = requestedExportPath
    }
  } catch (err) {
    if (version === requestVersion) {
      error.value = (err as Error).message || '无法加载设备折旧报告。'
      report.value = null
    }
  } finally {
    if (version === requestVersion) loading.value = false
  }
}
</script>

<template>
  <section class="depreciation-report" aria-labelledby="depreciation-report-title">
    <header class="report-header">
      <div>
        <h2 id="depreciation-report-title">设备折旧年度报告</h2>
        <p v-if="report">报告年度 {{ reportYear }} · 数据截至 {{ dateLabel(report.as_of_date) }}</p>
      </div>
      <a
        class="export-button"
        :href="report ? `${apiBase}${exportPath}` : undefined"
        :aria-disabled="!live || loading || !report"
        :class="{ disabled: !live || loading || !report }"
        @click="(!live || loading || !report) && $event.preventDefault()"
      >
        导出筛选结果 CSV
      </a>
    </header>

    <form class="filter-panel" @submit.prevent="loadReport">
      <label>
        <span>空间</span>
        <select v-model="roomId" :disabled="!live || !report">
          <option value="">全部空间</option>
          <option v-for="space in report?.filters.spaces ?? []" :key="space.room_id" :value="String(space.room_id)">
            {{ space.room_code }} · {{ space.room_name }}
          </option>
        </select>
      </label>
      <label>
        <span>资产类别</span>
        <select v-model="assetType" :disabled="!live || !report">
          <option value="">全部类别</option>
          <option v-for="option in report?.filters.asset_types ?? []" :key="option" :value="option">
            {{ option }}
          </option>
        </select>
      </label>
      <label>
        <span>年度</span>
        <select v-model="year" :disabled="!live || !report">
          <option v-for="option in report?.filters.years ?? []" :key="option" :value="String(option)">
            {{ option }} 年
          </option>
        </select>
      </label>
      <button type="submit" :disabled="!live || loading">{{ loading ? '正在查询…' : '查询报告' }}</button>
    </form>

    <p v-if="!live" class="state-message">启动后端并登录后即可查看设备折旧报告。</p>
    <p v-else-if="error" class="state-message error" role="alert">{{ error }}</p>
    <p v-else-if="loading && !report" class="state-message" role="status">正在加载折旧报告…</p>
    <template v-else-if="report">
      <section class="summary-grid" aria-label="折旧汇总">
        <article v-for="card in summaryCards" :key="card.label" class="summary-card">
          <span>{{ card.label }}</span>
          <strong>{{ card.value }}</strong>
        </article>
      </section>

      <div class="table-wrap">
        <table class="report-table">
          <thead>
            <tr>
              <th scope="col">年度</th>
              <th scope="col">空间</th>
              <th scope="col">资产类别</th>
              <th scope="col" class="numeric">设备数</th>
              <th scope="col" class="numeric">资产原值</th>
              <th scope="col" class="numeric">本年折旧</th>
              <th scope="col" class="numeric">累计折旧</th>
              <th scope="col" class="numeric">期末账面价值</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(item, index) in report.items" :key="`${item.year}-${item.room_id}-${item.asset_type}-${index}`">
              <td>{{ item.year }}</td>
              <td>{{ spaceLabel(item.room_code, item.room_name) }}</td>
              <td>{{ item.asset_type }}</td>
              <td class="numeric">{{ item.asset_count }}</td>
              <td class="numeric">{{ moneyLabel(item.original_value) }}</td>
              <td class="numeric">{{ moneyLabel(item.annual_depreciation) }}</td>
              <td class="numeric">{{ moneyLabel(item.accumulated_depreciation) }}</td>
              <td class="numeric">{{ moneyLabel(item.net_book_value) }}</td>
            </tr>
            <tr v-if="report.items.length === 0">
              <td colspan="8" class="empty-cell">该筛选条件下没有可折旧资产。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<style scoped>
.depreciation-report {
  display: grid;
  gap: 18px;
}

.report-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.report-header h2 {
  margin: 0;
  color: #17352f;
  font-size: 1.3rem;
}

.report-header p {
  margin: 5px 0 0;
  color: #60746e;
  font-size: 0.88rem;
}

.export-button,
.filter-panel button {
  display: inline-flex;
  min-height: 40px;
  align-items: center;
  justify-content: center;
  padding: 0 15px;
  border: 1px solid #137d68;
  border-radius: 8px;
  background: #137d68;
  color: #fff;
  font: inherit;
  font-weight: 650;
  text-decoration: none;
  cursor: pointer;
}

.export-button:hover,
.filter-panel button:hover:not(:disabled) {
  background: #0f6a59;
}

.export-button.disabled,
.filter-panel button:disabled {
  border-color: #c4ceca;
  background: #e9eeec;
  color: #72827d;
  cursor: not-allowed;
}

.filter-panel {
  display: flex;
  align-items: end;
  gap: 12px;
  flex-wrap: wrap;
  padding: 16px;
  border: 1px solid #dce6e2;
  border-radius: 10px;
  background: #f8fbfa;
}

.filter-panel label {
  display: grid;
  min-width: 170px;
  gap: 6px;
  color: #425a53;
  font-size: 0.85rem;
  font-weight: 600;
}

.filter-panel select {
  min-height: 40px;
  padding: 0 10px;
  border: 1px solid #cbd8d3;
  border-radius: 7px;
  background: #fff;
  color: #18332d;
  font: inherit;
}

.filter-panel select:disabled {
  color: #72827d;
  background: #f0f3f2;
}

.filter-panel button {
  min-width: 112px;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
}

.summary-card {
  display: grid;
  min-height: 90px;
  align-content: space-between;
  gap: 12px;
  padding: 15px 16px;
  border: 1px solid #dce6e2;
  border-radius: 10px;
  background: #fff;
}

.summary-card span {
  color: #60746e;
  font-size: 0.84rem;
}

.summary-card strong {
  color: #17352f;
  font-size: 1.14rem;
  font-variant-numeric: tabular-nums;
}

.table-wrap {
  overflow-x: auto;
  border: 1px solid #dce6e2;
  border-radius: 10px;
  background: #fff;
}

.report-table {
  width: 100%;
  border-collapse: collapse;
  white-space: nowrap;
}

.report-table th,
.report-table td {
  padding: 11px 13px;
  border-bottom: 1px solid #e6ece9;
  text-align: left;
}

.report-table th {
  background: #f5f9f7;
  color: #445a54;
  font-size: 0.82rem;
  font-weight: 650;
}

.report-table td {
  color: #263d36;
  font-size: 0.88rem;
}

.report-table tbody tr:last-child td {
  border-bottom: 0;
}

.report-table .numeric {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.empty-cell,
.state-message {
  padding: 20px;
  color: #60746e;
  text-align: center;
}

.state-message {
  margin: 0;
  border: 1px solid #dce6e2;
  border-radius: 10px;
  background: #fff;
}

.state-message.error {
  border-color: #e8bab5;
  background: #fff8f7;
  color: #a53e33;
}

@media (max-width: 650px) {
  .report-header {
    align-items: flex-start;
    flex-direction: column;
  }

  .filter-panel label {
    flex: 1 1 100%;
  }

  .filter-panel button,
  .export-button {
    width: 100%;
  }
}
</style>
