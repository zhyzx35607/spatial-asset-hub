<script setup lang="ts">
import { computed } from 'vue'
import type { Room, WorkflowOrder, WorkflowType } from '../types/spatial'
import {
  OWNERSHIP_META,
  STATUS_META,
  WORKFLOW_STATUS_LABELS,
  WORKFLOW_TYPE_LABELS,
} from '../utils/spatialColors'

const props = defineProps<{
  room: Room | null
  workflows: WorkflowOrder[]
}>()

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'quick-workflow', room: Room, wfType: WorkflowType): void
}>()

const relatedWorkflows = computed(() =>
  props.room ? props.workflows.filter((w) => w.room_id === props.room?.id) : [],
)

function formatCurrency(val: number): string {
  return `¥${(val / 10000).toFixed(2)}万`
}
</script>

<template>
  <aside v-if="room" class="drawer-backdrop" @click.self="emit('close')">
    <div class="drawer-panel" role="dialog" aria-label="房间空间资产详情">
      <div class="drawer-header">
        <div>
          <span class="room-code-pill">{{ room.room_code }}</span>
          <h3>{{ room.room_name }}</h3>
        </div>
        <button type="button" class="btn-icon" aria-label="关闭抽屉" @click="emit('close')">
          ✕
        </button>
      </div>

      <div class="drawer-body">
        <div class="kv-grid">
          <div class="kv-card">
            <span class="kv-label">使用状态</span>
            <strong>{{ STATUS_META[room.status]?.label || room.status }}</strong>
          </div>
          <div class="kv-card">
            <span class="kv-label">权属类型</span>
            <strong>{{ OWNERSHIP_META[room.ownership_type]?.label || room.ownership_type }}</strong>
          </div>
          <div class="kv-card">
            <span class="kv-label">使用面积 / 建筑面积</span>
            <strong>{{ room.usable_area_sqm }} ㎡ / {{ room.gross_area_sqm }} ㎡</strong>
          </div>
          <div class="kv-card">
            <span class="kv-label">当前使用部门</span>
            <strong>{{ room.department_name || '公共/未分配空间' }}</strong>
          </div>
          <div class="kv-card">
            <span class="kv-label">核定工位数</span>
            <strong>{{ room.workstation_capacity }} 个</strong>
          </div>
          <div class="kv-card">
            <span class="kv-label">权属证号 / 合同号</span>
            <code>{{ room.certificate_no }}</code>
          </div>
          <div class="kv-card">
            <span class="kv-label">资产原值 / 账面净值</span>
            <strong>{{ formatCurrency(room.asset_original_value) }} / {{ formatCurrency(room.net_book_value) }}</strong>
          </div>
          <div class="kv-card">
            <span class="kv-label">CAD 图层 / 乐观锁版本</span>
            <strong>{{ room.layer_name }} · v{{ room.version }}</strong>
          </div>
        </div>

        <div class="drawer-section">
          <h4>发起空间全生命周期流转</h4>
          <div class="quick-actions">
            <button
              type="button"
              class="btn btn-primary"
              @click="emit('quick-workflow', room, 'usage_allocation')"
            >
              调配使用部门
            </button>
            <button
              type="button"
              class="btn btn-secondary"
              @click="emit('quick-workflow', room, 'maintenance_order')"
            >
              发起设施报修
            </button>
            <button
              type="button"
              class="btn btn-outline"
              @click="emit('quick-workflow', room, 'space_configuration')"
            >
              空间配置核定
            </button>
            <button
              type="button"
              class="btn btn-outline"
              @click="emit('quick-workflow', room, 'ownership_registration')"
            >
              权属登记变更
            </button>
            <button
              type="button"
              class="btn btn-outline"
              @click="emit('quick-workflow', room, 'asset_disposal')"
            >
              出租/报废处置
            </button>
          </div>
        </div>

        <div class="drawer-section">
          <h4>关联业务审批工单 ({{ relatedWorkflows.length }})</h4>
          <div v-if="!relatedWorkflows.length" class="empty-tip">
            该房间暂无历史工单记录，可点击上方按钮直接发起。
          </div>
          <ul v-else class="mini-wf-list">
            <li v-for="wf in relatedWorkflows" :key="wf.id" class="mini-wf-item">
              <div class="mini-wf-top">
                <code>{{ wf.workflow_no }}</code>
                <span class="status-badge" :class="WORKFLOW_STATUS_LABELS[wf.status].badgeClass">
                  {{ WORKFLOW_STATUS_LABELS[wf.status].label }}
                </span>
              </div>
              <div class="mini-wf-title">
                [{{ WORKFLOW_TYPE_LABELS[wf.workflow_type] }}] {{ wf.title }}
              </div>
              <div class="muted-text">
                申请人: {{ wf.applicant }} · 版本 v{{ wf.version }}
              </div>
            </li>
          </ul>
        </div>
      </div>
    </div>
  </aside>
</template>
