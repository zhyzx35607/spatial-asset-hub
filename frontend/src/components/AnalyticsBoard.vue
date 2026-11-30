<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { Room } from '../types/spatial'

const props = defineProps<{ rooms: Room[]; live: boolean }>()
const sla = ref<Array<Record<string, unknown>>>([])
const range = ref<Array<Record<string, number | string>>>([])
const expense = ref<Array<{ method: string; amount: number }>>([])
onMounted(async () => {
  if (props.live) {
    const [service, utilization] = await Promise.all([
      fetch('/api/analytics/maintenance-sla').then((response) => response.json()),
      fetch('/api/analytics/utilization').then((response) => response.json()),
    ])
    sla.value = service
    range.value = utilization
  } else {
    const open = props.rooms.filter((room) => room.status === 'maintenance')
    sla.value = open.map((room) => ({ room_code: room.room_code, status: room.status, breached: false, overdue_hours: 0 }))
  }
  expense.value = ['straight_line', 'double_declining', 'sum_of_years'].map((method) => ({
    method, amount: props.rooms.reduce((sum, room) => sum + Math.max(0, room.asset_original_value - room.accumulated_depreciation), 0),
  }))
})
const average = computed(() => range.value.length
  ? (range.value.reduce((sum, row) => sum + Number(row.utilization_pct), 0) / range.value.length).toFixed(1)
  : props.rooms.length ? '—' : '0')
</script>
<template>
  <section style="display:grid;gap:18px">
    <article class="panel" style="padding:22px">
      <h2>资产折旧与维修 SLA</h2>
      <div style="display:flex;gap:32px;flex-wrap:wrap">
        <p>历史平均空间利用率 <strong>{{ average }}%</strong></p>
        <p>维修工单 <strong>{{ sla.length }}</strong></p>
        <p>SLA 超时 <strong>{{ sla.filter((item) => item.breached).length }}</strong></p>
      </div>
      <a href="/api/reports/depreciation.csv">下载年度折旧 CSV</a> ·
      <a href="/api/reports/depreciation.json?monthly=true">查看月度折旧 JSON</a> ·
      <a href="/api/reports/depreciation.html">打印审计报表</a>
    </article>
    <article class="panel" style="padding:22px"><h3>折旧方法净值对照</h3>
      <div v-for="row in expense" :key="row.method">{{ row.method }} · ¥{{ row.amount.toLocaleString() }}</div>
    </article>
    <article class="panel" style="padding:22px"><h3>维修 SLA 跟踪</h3>
      <table class="data-table"><thead><tr><th>工单</th><th>房间</th><th>状态</th><th>超时</th></tr></thead>
        <tbody><tr v-for="item in sla" :key="String(item.workflow_no ?? item.room_code)">
          <td>{{ item.workflow_no ?? '离线登记' }}</td><td>{{ item.room_code }}</td><td>{{ item.status }}</td>
          <td>{{ item.breached ? `${item.overdue_hours} 小时` : '正常' }}</td>
        </tr></tbody>
      </table>
    </article>
    <article v-if="range.length" class="panel" style="padding:22px"><h3>空间利用率时间序列</h3>
      <svg viewBox="0 0 700 160" role="img" aria-label="空间利用率时间序列" width="100%">
        <polyline :points="range.map((item, index) => `${index * 690 / Math.max(1, range.length - 1)},${150 - Number(item.utilization_pct) * 1.35}`).join(' ')"
          fill="none" stroke="#128d78" stroke-width="3" />
      </svg>
    </article>
  </section>
</template>
