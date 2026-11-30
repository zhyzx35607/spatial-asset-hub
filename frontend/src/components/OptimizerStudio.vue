<script setup lang="ts">
import { ref, watch } from 'vue'
import { requestJson } from '../services/api'
import type { Department, Room, WorkflowOrder } from '../types/spatial'
import { parsePlanningPrompt, solveOffline, type PlanningConstraints } from '../utils/offlinePlanning'

const props = defineProps<{
  rooms: Room[]; departments: Department[]; live: boolean
  actor: string; role: 'admin' | 'manager' | 'requester' | 'auditor'
}>()
const emit = defineEmits<{
  created: [orders: WorkflowOrder[]]
  notify: [message: string, error?: boolean]
}>()
const prompt = ref('消除超标部门超额，优先同楼层聚拢并保留公共会议室')
const constraints = ref<PlanningConstraints>({
  protected_room_ids: [], preserve_public_meetings: true, cluster_by_floor: true,
  allow_release: true, max_moves: null, floor_ids: [],
})
const plan = ref<ReturnType<typeof solveOffline> | null>(null)
const loading = ref(false)
const staging = ref(false)
watch([prompt, constraints], () => { plan.value = null }, { deep: true })

async function preview() {
  loading.value = true
  try {
    if (props.live) {
      plan.value = await requestJson('/api/planning/preview', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: prompt.value, constraints: constraints.value }),
      })
    } else {
      plan.value = solveOffline(props.rooms, props.departments,
        parsePlanningPrompt(prompt.value, props.rooms, constraints.value))
    }
  } catch (error) {
    emit('notify', (error as Error).message, true)
  } finally { loading.value = false }
}

async function createDrafts() {
  if (!plan.value?.moves.length) return
  if (props.role === 'auditor') return emit('notify', '审计角色无权创建审批草稿', true)
  try {
    staging.value = true
    let orders: WorkflowOrder[]
    if (props.live) {
      orders = await requestJson('/api/planning/drafts', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Actor': props.actor, 'X-Role': props.role },
        body: JSON.stringify({ reason: prompt.value.slice(0, 800), moves: plan.value.moves.map((move) => ({
          room_id: move.room_id, room_version: move.room_version, to_department_id: move.to_department_id,
        })) }),
      })
    } else {
      const now = new Date().toISOString()
      orders = plan.value.moves.map((move, index) => {
        const room = props.rooms.find((item) => item.id === move.room_id)!
        if (room?.version !== move.room_version) throw new Error('房间台账已变更，请重新预览')
        const department = props.departments.find((item) => item.id === move.to_department_id)
        return {
          id: 100000 + Date.now() % 1000000 + index,
          workflow_no: `WF-SIM-PLAN-${Date.now()}-${index + 1}`, workflow_type: 'usage_allocation',
          title: `空间调配 · ${room.room_code}`, room_id: room.id, room_code: room.room_code,
          room_name: room.room_name, target_department_id: move.to_department_id,
          target_department_name: department?.name ?? null, status: 'draft', applicant: props.actor,
          approver: null, reason: prompt.value,
          payload: { allocation_mode: move.to_department_id === null ? 'release' : 'assign',
            expected_room_version: move.room_version },
          version: 1, created_at: now, updated_at: now,
        } as WorkflowOrder
      })
    }
    emit('created', orders)
  } catch (error) { emit('notify', (error as Error).message, true) }
  finally { staging.value = false }
}
</script>

<template>
  <section class="panel" style="padding:24px;display:grid;gap:16px">
    <h2>智能空间规划中心</h2>
    <label>调配目标<textarea v-model="prompt" rows="3" style="display:block;width:100%;margin-top:8px" /></label>
    <div style="display:flex;gap:18px;flex-wrap:wrap">
      <label><input v-model="constraints.preserve_public_meetings" type="checkbox"> 保留公共会议室</label>
      <label><input v-model="constraints.cluster_by_floor" type="checkbox"> 同部门优先同层聚拢</label>
      <label><input v-model="constraints.allow_release" type="checkbox"> 允许释放至空置</label>
      <label>最多搬迁 <input  :value="constraints.max_moves ?? ''" @input="constraints.max_moves = ($event.target as HTMLInputElement).value === '' ? null : ($event.target as HTMLInputElement).valueAsNumber" type="number" min="0" style="width:72px"> 间</label>
    </div>
    <div style="display:flex;gap:12px">
      <button class="tab-btn active" :disabled="loading" @click="preview">{{ loading ? '计算中…' : '预览方案' }}</button>
      <button class="tab-btn" :disabled="staging || !plan?.moves.length || plan.status !== 'optimal'" @click="createDrafts">生成 {{ plan?.moves.length ?? 0 }} 张待审草稿</button>
    </div>
    <p v-if="plan" role="status">{{ plan.status === 'optimal' ? `找到方案，搬迁 ${plan.moves.length} 间空间` : '硬约束无可行方案' }}</p>
    <table v-if="plan?.after" class="data-table">
      <thead><tr><th>部门</th><th>调整前 (㎡)</th><th>调整后 (㎡)</th><th>定额 (㎡)</th></tr></thead>
      <tbody><tr v-for="before in plan.before.items" :key="before.department_id">
        <td>{{ before.department_name }}</td><td>{{ before.occupied_usable_area_sqm }}</td>
        <td>{{ plan.after.items.find((item) => item.department_id === before.department_id)?.occupied_usable_area_sqm }}</td>
        <td>{{ before.standard_quota_sqm }}</td>
      </tr></tbody>
    </table>
    <table v-if="plan?.moves.length" class="data-table"><tbody>
      <tr v-for="move in plan.moves" :key="move.room_id"><td>{{ move.room_code }}</td>
        <td>{{ departments.find((item) => item.id === move.from_department_id)?.name ?? '空置' }}</td>
        <td>→ {{ departments.find((item) => item.id === move.to_department_id)?.name ?? '空置' }}</td><td>{{ move.usable_area_sqm }}㎡</td></tr>
    </tbody></table>
  </section>
</template>
