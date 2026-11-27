<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import type {
  AuditLog,
  Department,
  Role,
  Room,
  WorkflowOrder,
  WorkflowStatus,
  WorkflowType,
} from '../types/spatial'
import { WORKFLOW_STATUS_LABELS, WORKFLOW_TYPE_LABELS } from '../utils/spatialColors'

const props = defineProps<{
  workflows: WorkflowOrder[]
  rooms: Room[]
  departments: Department[]
  currentRole: Role
  currentActor: string
  activeAudits: AuditLog[]
  selectedAuditOrderNo: string | null
  presetDraft: { room: Room; wfType: WorkflowType } | null
}>()

const emit = defineEmits<{
  (
    e: 'create-order',
    payload: {
      workflow_type: WorkflowType
      title: string
      room_id: number
      target_department_id: number | null
      applicant: string
      reason: string
      payload: Record<string, unknown>
      auto_submit: boolean
    },
  ): void
  (
    e: 'transition-order',
    order: WorkflowOrder,
    action: 'submit' | 'approve' | 'reject' | 'execute',
  ): void
  (e: 'inspect-audits', order: WorkflowOrder): void
  (e: 'consume-preset'): void
}>()

const filterType = ref<WorkflowType | 'all'>('all')
const filterStatus = ref<WorkflowStatus | 'all'>('all')
const showCreateModal = ref(false)

const form = reactive({
  workflow_type: 'usage_allocation' as WorkflowType,
  title: '',
  room_id: 0,
  target_department_id: null as number | null,
  reason: '',
  workstation_capacity: 20,
  certificate_no: 'CERT-NEB-2026-NEW',
  disposal_mode: 'lease_out',
  auto_submit: true,
})

watch(
  () => props.presetDraft,
  (preset) => {
    if (!preset) return
    form.workflow_type = preset.wfType
    form.room_id = preset.room.id
    form.target_department_id = preset.room.department_id ?? props.departments[0]?.id ?? null
    form.workstation_capacity = preset.room.workstation_capacity || 16
    form.title = `${preset.room.room_code} ${preset.room.room_name} - ${WORKFLOW_TYPE_LABELS[preset.wfType]}申请`
    form.reason = `基于数字孪生平面图发起 ${preset.room.room_code} 空间变更流程`
    showCreateModal.value = true
    emit('consume-preset')
  },
  { immediate: true },
)

const filteredWorkflows = computed(() =>
  props.workflows.filter((w) => {
    if (filterType.value !== 'all' && w.workflow_type !== filterType.value) return false
    if (filterStatus.value !== 'all' && w.status !== filterStatus.value) return false
    return true
  }),
)

const canCreateOrSubmit = computed(() => props.currentRole !== 'auditor')
const canApproveOrExecute = computed(
  () => props.currentRole === 'admin' || props.currentRole === 'manager',
)

function openBlankModal() {
  const firstRoom = props.rooms[0]
  form.room_id = firstRoom?.id ?? 1
  form.target_department_id = props.departments[0]?.id ?? null
  form.title = firstRoom
    ? `${firstRoom.room_code} ${WORKFLOW_TYPE_LABELS[form.workflow_type]}申请`
    : '新建空间资产流转申请'
  form.reason = ''
  showCreateModal.value = true
}

function submitCreate() {
  if (!form.title.trim() || !form.room_id) return
  const extraPayload: Record<string, unknown> = {}
  if (form.workflow_type === 'usage_allocation') {
    extraPayload.allocation_mode = 'assign'
    extraPayload.workstation_capacity = form.workstation_capacity
  } else if (form.workflow_type === 'space_configuration') {
    extraPayload.workstation_capacity = form.workstation_capacity
    extraPayload.reserve_space = true
  } else if (form.workflow_type === 'ownership_registration') {
    extraPayload.ownership_type = 'shared_equity'
    extraPayload.certificate_no = form.certificate_no
  } else if (form.workflow_type === 'maintenance_order') {
    extraPayload.maintenance_stage = 'in_maintenance'
  } else if (form.workflow_type === 'asset_disposal') {
    extraPayload.disposal_mode = form.disposal_mode
  }

  emit('create-order', {
    workflow_type: form.workflow_type,
    title: form.title.trim(),
    room_id: form.room_id,
    target_department_id: form.target_department_id,
    applicant: props.currentActor,
    reason: form.reason.trim(),
    payload: extraPayload,
    auto_submit: form.auto_submit,
  })
  showCreateModal.value = false
}
</script>

<template>
  <section class="panel wf-layout">
    <div class="wf-main">
      <div class="section-header">
        <div>
          <h3>五态全生命周期审批工单中心</h3>
          <p class="muted-text">
            覆盖权属登记、配置核定、调配使用、设施维修、处置利用；内置 RBAC 权限拦截与整数 <code>version</code> 乐观锁并发保护。
          </p>
        </div>
        <button
          type="button"
          class="btn btn-primary"
          :disabled="!canCreateOrSubmit"
          @click="openBlankModal"
        >
          + 新建业务工单
        </button>
      </div>

      <div class="filter-bar">
        <select v-model="filterType" class="input-select" aria-label="按业务类型筛选">
          <option value="all">全部五类业务</option>
          <option v-for="(label, key) in WORKFLOW_TYPE_LABELS" :key="key" :value="key">
            {{ label }}
          </option>
        </select>

        <select v-model="filterStatus" class="input-select" aria-label="按工单状态筛选">
          <option value="all">全部流转状态</option>
          <option v-for="(meta, key) in WORKFLOW_STATUS_LABELS" :key="key" :value="key">
            {{ meta.label }}
          </option>
        </select>

        <span class="muted-text">
          当前操作身份：<code>{{ currentActor }}</code>（角色：<strong>{{ currentRole }}</strong>）
        </span>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>工单编号</th>
              <th>业务类型</th>
              <th>空间对象</th>
              <th>工单标题与事由</th>
              <th>目标部门</th>
              <th>状态 / 乐观锁</th>
              <th>流转操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="wf in filteredWorkflows" :key="wf.id">
              <td><code>{{ wf.workflow_no }}</code></td>
              <td>{{ WORKFLOW_TYPE_LABELS[wf.workflow_type] }}</td>
              <td>
                <strong>{{ wf.room_code }}</strong>
                <div class="muted-text">{{ wf.room_name }}</div>
              </td>
              <td>
                <div class="wf-title-cell">{{ wf.title }}</div>
                <div class="muted-text">{{ wf.reason || '—' }}</div>
              </td>
              <td>{{ wf.target_department_name || '—' }}</td>
              <td>
                <span class="status-badge" :class="WORKFLOW_STATUS_LABELS[wf.status].badgeClass">
                  {{ WORKFLOW_STATUS_LABELS[wf.status].label }}
                </span>
                <div class="muted-text">v{{ wf.version }} · {{ wf.applicant }}</div>
              </td>
              <td class="actions-cell">
                <button
                  v-if="wf.status === 'draft'"
                  type="button"
                  class="btn btn-xs btn-primary"
                  :disabled="!canCreateOrSubmit"
                  @click="emit('transition-order', wf, 'submit')"
                >
                  提交审批
                </button>
                <button
                  v-if="wf.status === 'submitted'"
                  type="button"
                  class="btn btn-xs btn-primary"
                  :disabled="!canApproveOrExecute"
                  @click="emit('transition-order', wf, 'approve')"
                >
                  批准
                </button>
                <button
                  v-if="wf.status === 'submitted'"
                  type="button"
                  class="btn btn-xs btn-danger"
                  :disabled="!canApproveOrExecute"
                  @click="emit('transition-order', wf, 'reject')"
                >
                  驳回
                </button>
                <button
                  v-if="wf.status === 'approved'"
                  type="button"
                  class="btn btn-xs btn-accent"
                  :disabled="!canApproveOrExecute"
                  @click="emit('transition-order', wf, 'execute')"
                >
                  执行台账变更
                </button>
                <button
                  type="button"
                  class="btn btn-xs btn-outline"
                  @click="emit('inspect-audits', wf)"
                >
                  审计轨迹
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <aside class="wf-audit-pane">
      <h4>
        不可篡改审计时间轴
        <span v-if="selectedAuditOrderNo">({{ selectedAuditOrderNo }})</span>
      </h4>
      <div v-if="!activeAudits.length" class="empty-tip">
        点击任意工单右侧「审计轨迹」回放状态变迁与台账快照。
      </div>
      <ol v-else class="audit-timeline">
        <li v-for="log in activeAudits" :key="log.id" class="audit-item">
          <div class="audit-dot" />
          <div class="audit-content">
            <div class="audit-head">
              <strong>{{ log.action }}</strong>
              <span class="muted-text">v{{ log.version_snapshot }}</span>
            </div>
            <div class="audit-transition">
              <code>{{ log.from_status || 'init' }}</code> → <code>{{ log.to_status }}</code>
            </div>
            <div class="muted-text">
              操作人：{{ log.actor }} ({{ log.actor_role }}) · {{ log.created_at }}
            </div>
            <div v-if="log.comment" class="audit-comment">{{ log.comment }}</div>
          </div>
        </li>
      </ol>
    </aside>

    <!-- Create Workflow Modal -->
    <div v-if="showCreateModal" class="modal-backdrop" @click.self="showCreateModal = false">
      <div class="modal-card" role="dialog" aria-label="新建生命周期审批工单">
        <h3>新建空间生命周期工单</h3>
        <div class="form-grid">
          <label>
            <span>业务类型</span>
            <select v-model="form.workflow_type" class="input-select">
              <option v-for="(label, key) in WORKFLOW_TYPE_LABELS" :key="key" :value="key">
                {{ label }}
              </option>
            </select>
          </label>

          <label>
            <span>目标房间</span>
            <select v-model.number="form.room_id" class="input-select">
              <option v-for="r in rooms" :key="r.id" :value="r.id">
                {{ r.room_code }} - {{ r.room_name }} ({{ r.usable_area_sqm }}㎡)
              </option>
            </select>
          </label>

          <label>
            <span>关联使用部门</span>
            <select v-model="form.target_department_id" class="input-select">
              <option :value="null">不指定部门（公共/对外处置）</option>
              <option v-for="d in departments" :key="d.id" :value="d.id">
                {{ d.name }} (编制 {{ d.authorized_headcount }}人)
              </option>
            </select>
          </label>

          <label v-if="form.workflow_type === 'usage_allocation' || form.workflow_type === 'space_configuration'">
            <span>核定工位数</span>
            <input v-model.number="form.workstation_capacity" type="number" min="0" class="input-text" />
          </label>

          <label v-if="form.workflow_type === 'ownership_registration'">
            <span>不动产权属证号</span>
            <input v-model="form.certificate_no" type="text" class="input-text" />
          </label>

          <label v-if="form.workflow_type === 'asset_disposal'">
            <span>处置方式</span>
            <select v-model="form.disposal_mode" class="input-select">
              <option value="lease_out">对外出租孵化</option>
              <option value="retire">封存报废核销</option>
            </select>
          </label>

          <label class="full-span">
            <span>工单标题</span>
            <input v-model="form.title" type="text" class="input-text" placeholder="请输入工单标题" />
          </label>

          <label class="full-span">
            <span>申请事由与测算依据</span>
            <textarea v-model="form.reason" rows="3" class="input-text" placeholder="说明空间变更原因与定额依据" />
          </label>

          <label class="checkbox-row full-span">
            <input v-model="form.auto_submit" type="checkbox" />
            <span>创建后立即提交进入待审批状态（取消勾选则保存为草稿）</span>
          </label>
        </div>

        <div class="modal-footer">
          <button type="button" class="btn btn-outline" @click="showCreateModal = false">取消</button>
          <button type="button" class="btn btn-primary" @click="submitCreate">确认发起工单</button>
        </div>
      </div>
    </div>
  </section>
</template>
