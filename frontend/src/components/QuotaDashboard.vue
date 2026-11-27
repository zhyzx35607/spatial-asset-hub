<script setup lang="ts">
import { computed } from 'vue'
import type { QuotaSummary, Room } from '../types/spatial'
import { generateCsvContent } from '../utils/dxfClientFallback'
import { QUOTA_ALERT_COLORS } from '../utils/spatialColors'

const props = defineProps<{
  quotaSummary: QuotaSummary
  rooms: Room[]
  isLiveBackend: boolean
}>()

const maxArea = computed(() => {
  const vals = props.quotaSummary.items.flatMap((i) => [
    i.standard_quota_sqm,
    i.occupied_usable_area_sqm,
  ])
  return Math.max(...vals, 100)
})

function barWidthPct(val: number): string {
  return `${Math.min(100, Math.round((val / maxArea.value) * 100))}%`
}

function triggerBrowserDownload(filename: string, content: string) {
  const blob = new Blob([content], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

function exportQuotasCsv() {
  if (props.isLiveBackend) {
    window.open('/api/reports/quotas.csv', '_blank')
    return
  }
  const csv = generateCsvContent(
    [
      '部门编码',
      '部门名称',
      '序列类别',
      '核定编制人数',
      '人均标准(㎡)',
      '公共辅房补贴(㎡)',
      '核定定额面积(㎡)',
      '实际占用使用面积(㎡)',
      '超缺差额(㎡)',
      '定额使用率(%)',
      '超标率(%)',
      '预警等级',
    ],
    props.quotaSummary.items.map((i) => [
      i.department_code,
      i.department_name,
      i.category,
      i.authorized_headcount,
      i.per_capita_quota_sqm,
      i.shared_allowance_sqm,
      i.standard_quota_sqm,
      i.occupied_usable_area_sqm,
      i.delta_sqm,
      i.utilization_pct,
      i.over_quota_rate_pct,
      i.alert_level,
    ]),
  )
  triggerBrowserDownload('nebula_department_quota_report.csv', csv)
}

function exportRoomsLedgerCsv() {
  if (props.isLiveBackend) {
    window.open('/api/reports/rooms.csv', '_blank')
    return
  }
  const csv = generateCsvContent(
    [
      '房间号',
      '房间名称',
      '空间用途',
      '权属类型',
      '使用状态',
      '使用部门',
      '建筑面积(㎡)',
      '使用面积(㎡)',
      '核定工位数',
      '资产原值(元)',
      '资产净值(元)',
    ],
    props.rooms.map((r) => [
      r.room_code,
      r.room_name,
      r.room_type,
      r.ownership_type,
      r.status,
      r.department_name || '未分配',
      r.gross_area_sqm,
      r.usable_area_sqm,
      r.workstation_capacity,
      r.asset_original_value,
      r.net_book_value,
    ]),
  )
  triggerBrowserDownload('nebula_spatial_ledger_statement.csv', csv)
}
</script>

<template>
  <section class="panel quota-panel">
    <div class="section-header">
      <div>
        <h3>部门办公面积定额核算与超标预警大盘</h3>
        <p class="muted-text">
          核算公式：<code>核定定额面积 = 编制人数 × 人均标准面积 + 公共辅房面积补贴</code>；实时比对在用与预留空间使用面积。
        </p>
      </div>
      <div class="export-group">
        <button type="button" class="btn btn-outline" @click="exportRoomsLedgerCsv">
          导出空间资产对账单 CSV
        </button>
        <button type="button" class="btn btn-primary" @click="exportQuotasCsv">
          导出定额核算报表 CSV
        </button>
      </div>
    </div>

    <div class="quota-summary-strip">
      <div class="metric-mini">
        <span>全园核定定额总计</span>
        <strong>{{ quotaSummary.total_standard_quota_sqm }} ㎡</strong>
      </div>
      <div class="metric-mini">
        <span>部门实际占用使用面积</span>
        <strong>{{ quotaSummary.total_occupied_usable_sqm }} ㎡</strong>
      </div>
      <div class="metric-mini alert-red">
        <span>超标预警部门</span>
        <strong>{{ quotaSummary.over_quota_department_count }} 个</strong>
      </div>
      <div class="metric-mini alert-amber">
        <span>临界关注部门 (90%-100%)</span>
        <strong>{{ quotaSummary.warning_department_count }} 个</strong>
      </div>
      <div class="metric-mini alert-green">
        <span>定额合规部门</span>
        <strong>{{ quotaSummary.compliant_department_count }} 个</strong>
      </div>
    </div>

    <div class="quota-bars-grid">
      <div
        v-for="item in quotaSummary.items"
        :key="item.department_id"
        class="quota-card"
        :data-dept="item.department_code"
      >
        <div class="quota-card-head">
          <div>
            <strong>{{ item.department_name }}</strong>
            <span class="muted-text">
              ({{ item.department_code }} · {{ item.category }} · 编制 {{ item.authorized_headcount }}人)
            </span>
          </div>
          <span
            class="alert-pill"
            :style="{
              backgroundColor: QUOTA_ALERT_COLORS[item.alert_level].fill + '22',
              color: QUOTA_ALERT_COLORS[item.alert_level].stroke,
              borderColor: QUOTA_ALERT_COLORS[item.alert_level].fill,
            }"
          >
            {{ QUOTA_ALERT_COLORS[item.alert_level].label }}
          </span>
        </div>

        <div class="bar-compare">
          <div class="bar-row">
            <span class="bar-label">标准定额</span>
            <div class="bar-track">
              <div
                class="bar-fill bar-standard"
                :style="{ width: barWidthPct(item.standard_quota_sqm) }"
              />
            </div>
            <span class="bar-val">{{ item.standard_quota_sqm }} ㎡</span>
          </div>

          <div class="bar-row">
            <span class="bar-label">实际占用</span>
            <div class="bar-track">
              <div
                class="bar-fill"
                :style="{
                  width: barWidthPct(item.occupied_usable_area_sqm),
                  backgroundColor: QUOTA_ALERT_COLORS[item.alert_level].fill,
                }"
              />
            </div>
            <span class="bar-val">{{ item.occupied_usable_area_sqm }} ㎡</span>
          </div>
        </div>

        <div class="quota-card-foot">
          <span>分配房间：<strong>{{ item.assigned_room_count }}</strong> 间 ({{ item.workstation_count }} 工位)</span>
          <span>定额使用率：<strong>{{ item.utilization_pct }}%</strong></span>
          <span :class="{ 'text-danger': item.delta_sqm > 0 }">
            差额：<strong>{{ item.delta_sqm > 0 ? `+${item.delta_sqm}` : item.delta_sqm }} ㎡</strong>
            <template v-if="item.over_quota_rate_pct > 0">
              (超标 {{ item.over_quota_rate_pct }}%)
            </template>
          </span>
        </div>
      </div>
    </div>
  </section>
</template>
