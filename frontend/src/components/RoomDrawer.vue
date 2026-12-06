<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import type { CheckoutDetail, Room, WorkflowOrder, WorkflowType } from '../types/spatial'
import {
  OWNERSHIP_META,
  STATUS_META,
  WORKFLOW_STATUS_LABELS,
  WORKFLOW_TYPE_LABELS,
} from '../utils/spatialColors'

const props = defineProps<{
  room: Room | null
  workflows: WorkflowOrder[]
  live?: boolean
}>()

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'quick-workflow', room: Room, wfType: WorkflowType): void
  (e: 'checkout-updated'): void
  (e: 'locate-floorplan', roomId: number): void
  (e: 'print-label', room: Room): void
  (e: 'start-room-inventory', room: Room): void
}>()

const relatedWorkflows = computed(() =>
  props.room ? props.workflows.filter((w) => w.room_id === props.room?.id) : [],
)

function formatCurrency(val: number): string {
  return `¥${(val / 10000).toFixed(2)}万`
}

const checkoutDetail = ref<CheckoutDetail | null>(null)
const checkoutError = ref('')
const checkoutLoading = ref(false)
const checkoutSaving = ref(false)
const borrower = ref('')
const dueDate = ref(defaultDueDate())
const handoffNote = ref('')
const returnNote = ref('')

const activeLoan = computed(() => checkoutDetail.value?.current_loan ?? null)
const availability = computed(() => {
  const asset = checkoutDetail.value?.asset ?? props.room
  if (activeLoan.value && asset?.due_status) return asset.due_status
  return asset?.availability ?? 'available'
})
const availabilityText = computed(() => {
  if (availability.value === 'overdue') return 'Overdue'
  if (availability.value === 'upcoming') return 'Due soon'
  if (activeLoan.value) return 'Checked out'
  return 'Available'
})

watch(() => [props.room?.id, props.live] as const, () => {
  checkoutDetail.value = null
  checkoutError.value = ''
  borrower.value = ''
  dueDate.value = defaultDueDate()
  handoffNote.value = ''
  returnNote.value = ''
  if (props.room && props.live) void loadCheckoutDetail()
}, { immediate: true })

function defaultDueDate(): string {
  const date = new Date()
  date.setDate(date.getDate() + 7)
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

async function loadCheckoutDetail() {
  if (!props.room) return
  checkoutLoading.value = true
  try {
    checkoutDetail.value = await spatialApi.getCheckoutAsset(props.room.id)
    checkoutError.value = ''
  } catch (error) {
    checkoutError.value = (error as Error).message || 'Could not load checkout history.'
  } finally {
    checkoutLoading.value = false
  }
}

async function checkOut() {
  if (!props.room) return
  checkoutSaving.value = true
  checkoutError.value = ''
  try {
    await spatialApi.checkoutAsset(props.room.id, {
      borrower: borrower.value.trim(),
      due_date: dueDate.value,
      handoff_note: handoffNote.value.trim(),
    })
    await loadCheckoutDetail()
    emit('checkout-updated')
  } catch (error) {
    checkoutError.value = (error as Error).message || 'Could not check out this asset.'
  } finally {
    checkoutSaving.value = false
  }
}

async function recordReturn() {
  if (!activeLoan.value) return
  checkoutSaving.value = true
  checkoutError.value = ''
  try {
    await spatialApi.returnCheckout(activeLoan.value.id, returnNote.value.trim())
    returnNote.value = ''
    await loadCheckoutDetail()
    emit('checkout-updated')
  } catch (error) {
    checkoutError.value = (error as Error).message || 'Could not record this return.'
  } finally {
    checkoutSaving.value = false
  }
}

function dateLabel(value: string | null | undefined): string {
  return value ? value.replace('T', ' ').slice(0, 16) : '—'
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

        <div class="drawer-section asset-label-action">
          <div>
            <strong>资产二维码标签</strong>
            <span>打印后可直接打开此资产详情。</span>
          </div>
          <button class="btn btn-outline" type="button" :disabled="!live" @click="emit('print-label', room)">打印标签</button>
        </div>

        <div class="drawer-section room-inventory-action">
          <div>
            <strong>盘点此房间资产</strong>
            <span>建立或继续此房间的盘点，并保存应有资产快照。</span>
          </div>
          <button class="btn btn-primary" type="button" :disabled="!live" data-testid="start-room-inventory-from-detail" @click="emit('start-room-inventory', room)">开始盘点</button>
        </div>

        <div class="drawer-section floorplan-location-link">
          <div>
            <strong>Physical location</strong>
            <span>Open this asset on its floor plan</span>
          </div>
          <button class="btn btn-outline" type="button" @click="emit('locate-floorplan', room.id)">Find on floor plan</button>
        </div>

        <div class="drawer-section checkout-detail-section">
          <div class="checkout-detail-heading">
            <h4>Checkout</h4>
            <span class="checkout-status" :class="`is-${availability}`">{{ availabilityText }}</span>
          </div>
          <div v-if="!live" class="empty-tip">Connect the live backend to record checkouts and returns.</div>
          <template v-else>
            <p v-if="checkoutError" class="checkout-error" role="alert">{{ checkoutError }}</p>
            <p v-if="checkoutLoading" class="muted-text">Loading checkout history…</p>
            <form v-else-if="!activeLoan" class="checkout-form" @submit.prevent="checkOut">
              <label>
                Borrower
                <input v-model="borrower" class="input-text" type="text" maxlength="120" required autocomplete="name">
              </label>
              <label>
                Due back
                <input v-model="dueDate" class="input-text" type="date" required>
              </label>
              <label class="checkout-full-width">
                Handoff note
                <textarea v-model="handoffNote" class="input-text" rows="2" maxlength="1000" placeholder="Condition or accessories handed over"></textarea>
              </label>
              <button class="btn btn-primary checkout-full-width" type="submit" :disabled="checkoutSaving || !borrower.trim() || !dueDate">{{ checkoutSaving ? 'Saving…' : 'Check out asset' }}</button>
            </form>
            <form v-else class="checkout-form" @submit.prevent="recordReturn">
              <div class="checkout-current-loan checkout-full-width">
                <strong>Held by {{ activeLoan.borrower }}</strong>
                <span>Due {{ dateLabel(activeLoan.due_date) }}</span>
              </div>
              <label class="checkout-full-width">
                Return note
                <textarea v-model="returnNote" class="input-text" rows="2" maxlength="1000" placeholder="Condition on return"></textarea>
              </label>
              <button class="btn btn-accent checkout-full-width" type="submit" :disabled="checkoutSaving">{{ checkoutSaving ? 'Saving…' : 'Record return' }}</button>
            </form>
            <div class="checkout-history">
              <h5>Checkout history</h5>
              <p v-if="!checkoutDetail?.history.length" class="empty-tip">No checkout history.</p>
              <ul v-else class="checkout-history-list">
                <li v-for="loan in checkoutDetail.history" :key="loan.id">
                  <div class="checkout-history-top">
                    <strong>{{ loan.borrower }}</strong>
                    <a :href="spatialApi.checkoutReceiptUrl(loan.id)" target="_blank" rel="noopener">Print receipt</a>
                  </div>
                  <span>Checked out {{ dateLabel(loan.checked_out_at) }} · Due {{ dateLabel(loan.due_date) }}</span>
                  <span v-if="loan.returned_at">Returned {{ dateLabel(loan.returned_at) }}</span>
                  <span v-if="loan.handoff_note">Handoff: {{ loan.handoff_note }}</span>
                  <span v-if="loan.return_note">Return: {{ loan.return_note }}</span>
                </li>
              </ul>
            </div>
          </template>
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

<style scoped>
.checkout-detail-heading,
.checkout-history-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.floorplan-location-link {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border: 1px solid #dfe9e4;
  border-radius: 9px;
  padding: 12px;
  background: #f7faf8;
}

.asset-label-action {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border: 1px solid #dfe9e4;
  border-radius: 9px;
  padding: 12px;
  background: #f7faf8;
}

.room-inventory-action {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border: 1px solid #dfe9e4;
  border-radius: 9px;
  padding: 12px;
  background: #f7faf8;
}

.room-inventory-action > div {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.room-inventory-action strong {
  color: #37574c;
  font-size: 12px;
}

.room-inventory-action span {
  color: #778780;
  font-size: 11px;
}

.asset-label-action > div {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.asset-label-action strong {
  color: #37574c;
  font-size: 12px;
}

.asset-label-action span {
  color: #778780;
  font-size: 11px;
}

.floorplan-location-link > div {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.floorplan-location-link strong {
  color: #37574c;
  font-size: 12px;
}

.floorplan-location-link span {
  color: #778780;
  font-size: 11px;
}

.checkout-detail-heading h4,
.checkout-history h5 {
  margin: 0;
}

.checkout-form {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 9px;
  margin-top: 10px;
}

.checkout-form label {
  display: flex;
  flex-direction: column;
  gap: 5px;
  color: #475569;
  font-size: 12px;
  font-weight: 600;
}

.checkout-form .input-text {
  width: 100%;
  font: inherit;
}

.checkout-form textarea {
  resize: vertical;
}

.checkout-full-width {
  grid-column: 1 / -1;
}

.checkout-current-loan {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  padding: 10px;
  border-radius: 8px;
  background: #f8fafc;
  font-size: 13px;
}

.checkout-history {
  margin-top: 16px;
}

.checkout-history h5 {
  margin-bottom: 8px;
  font-size: 13px;
}

.checkout-history-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 0;
  margin: 0;
  list-style: none;
}

.checkout-history-list li {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 9px 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  color: #475569;
  font-size: 11.5px;
}

.checkout-history-top {
  color: var(--text);
  font-size: 12px;
}

.checkout-history-top a {
  color: var(--primary);
  font-weight: 600;
}

.checkout-error {
  padding: 8px 10px;
  border-radius: 8px;
  background: #fef2f2;
  color: #b91c1c;
  font-size: 12px;
}

.checkout-status {
  display: inline-block;
  padding: 3px 9px;
  border-radius: 999px;
  background: #dcfce7;
  color: #166534;
  font-size: 11.5px;
  font-weight: 700;
}

.checkout-status.is-checked_out,
.checkout-status.is-upcoming {
  background: #fef3c7;
  color: #92400e;
}

.checkout-status.is-overdue {
  background: #fee2e2;
  color: #991b1b;
}
</style>
