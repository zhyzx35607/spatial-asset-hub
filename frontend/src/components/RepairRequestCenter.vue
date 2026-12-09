<script setup lang="ts">
import { ref, watch } from 'vue'
import { repairRequestsApi } from '../services/repairRequestsApi'
import type { RepairRequest, RepairRequestStatus } from '../types/repairRequests'
import type { Room } from '../types/spatial'

const props = defineProps<{
  live: boolean
  rooms: Room[]
  initialRoomId?: number | null
}>()

const statusOptions: Array<{ value: RepairRequestStatus | ''; label: string }> = [
  { value: '', label: '全部状态' },
  { value: 'pending', label: '待处理' },
  { value: 'in_progress', label: '处理中' },
  { value: 'completed', label: '已完成' },
]

const requests = ref<RepairRequest[]>([])
const roomFilterId = ref<number | null>(props.initialRoomId ?? null)
const statusFilter = ref<RepairRequestStatus | ''>('pending')
const drafts = ref<Record<number, { status: RepairRequestStatus; note: string }>>({})
const loading = ref(false)
const savingId = ref<number | null>(null)
const error = ref('')
const notice = ref('')
let loadVersion = 0

watch(() => [props.live, roomFilterId.value, statusFilter.value] as const, () => {
  void loadRequests()
}, { immediate: true })

watch(() => props.initialRoomId, (roomId) => {
  roomFilterId.value = roomId ?? null
})

async function loadRequests() {
  const version = ++loadVersion
  if (!props.live) {
    requests.value = []
    drafts.value = {}
    loading.value = false
    return
  }
  loading.value = true
  error.value = ''
  try {
    const records = await repairRequestsApi.list({
      room_id: roomFilterId.value,
      status: statusFilter.value,
    })
    if (version !== loadVersion) return
    requests.value = records
    drafts.value = Object.fromEntries(requests.value.map((request) => [request.id, {
      status: request.status,
      note: request.handler_note,
    }]))
  } catch (cause) {
    if (version === loadVersion) {
      requests.value = []
      drafts.value = {}
      error.value = (cause as Error).message || '报修列表加载失败。'
    }
  } finally {
    if (version === loadVersion) loading.value = false
  }
}

function draftFor(request: RepairRequest) {
  return drafts.value[request.id] ?? { status: request.status, note: request.handler_note }
}

async function saveProgress(request: RepairRequest) {
  const draft = draftFor(request)
  if (!draft.note.trim()) {
    error.value = '请填写处理说明。'
    return
  }
  savingId.value = request.id
  error.value = ''
  notice.value = ''
  try {
    const updated = await repairRequestsApi.update(request.id, {
      status: draft.status,
      note: draft.note.trim(),
    })
    requests.value = requests.value.map((item) => item.id === updated.id ? updated : item)
    drafts.value[updated.id] = { status: updated.status, note: updated.handler_note }
    notice.value = `已更新 ${updated.asset_id} 的处理进度。`
    if (statusFilter.value && statusFilter.value !== updated.status) await loadRequests()
  } catch (cause) {
    error.value = (cause as Error).message || '处理进度保存失败。'
  } finally {
    savingId.value = null
  }
}

function roomLabel(request: RepairRequest): string {
  const room = props.rooms.find((item) => item.id === request.room_id)
  if (room) return `${room.room_code} · ${room.room_name}`
  if (request.room_code || request.room_name) {
    return [request.room_code, request.room_name].filter(Boolean).join(' · ')
  }
  return '未分配空间'
}

function statusLabel(status: RepairRequestStatus): string {
  return statusOptions.find((option) => option.value === status)?.label ?? status
}

function dateLabel(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString('zh-CN') : '—'
}
</script>

<template>
  <section class="panel repair-request-center">
    <div class="section-header">
      <div>
        <h2>设备报修处理</h2>
        <p class="muted-text">按空间和状态筛选报修，更新进度并记录处理说明。</p>
      </div>
      <button class="btn btn-outline" type="button" :disabled="!live || loading" @click="loadRequests">
        {{ loading ? '正在加载…' : '刷新列表' }}
      </button>
    </div>

    <p v-if="!live" class="empty-tip">连接资产服务后可查看和处理设备报修。</p>
    <p v-if="error" class="repair-request-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="repair-request-notice" role="status">{{ notice }}</p>

    <template v-if="live">
      <div class="filter-bar repair-request-filters">
        <label>
          空间
          <select v-model.number="roomFilterId" class="input-select" aria-label="按空间筛选报修">
            <option :value="null">全部空间</option>
            <option v-for="room in rooms" :key="room.id" :value="room.id">
              {{ room.room_code }} · {{ room.room_name }}
            </option>
          </select>
        </label>
        <label>
          状态
          <select v-model="statusFilter" class="input-select" aria-label="按状态筛选报修">
            <option v-for="option in statusOptions" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
        </label>
      </div>

      <p v-if="!loading && !error && requests.length === 0" class="empty-tip repair-request-empty">
        当前筛选条件下没有报修记录。
      </p>

      <div v-if="requests.length" class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>设备与空间</th>
              <th>故障描述</th>
              <th>进度与处理说明</th>
              <th>更新</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="request in requests" :key="request.id">
              <td class="repair-request-asset">
                <a :href="repairRequestsApi.assetUrl(request.asset_id)">{{ request.asset_name }}</a>
                <span>{{ request.asset_id }}</span>
                <span>{{ roomLabel(request) }}</span>
                <span>提交人 {{ request.submitted_by }}</span>
                <span>{{ dateLabel(request.submitted_at) }}</span>
              </td>
              <td class="repair-request-description">{{ request.description }}</td>
              <td>
                <div class="repair-request-edit">
                  <label>
                    状态
                    <select v-model="draftFor(request).status" class="input-select" :aria-label="`${request.asset_id} 的处理状态`">
                      <option v-for="option in statusOptions.slice(1)" :key="option.value" :value="option.value">
                        {{ option.label }}
                      </option>
                    </select>
                  </label>
                  <label>
                    处理说明
                    <textarea
                      v-model="draftFor(request).note"
                      class="input-text repair-request-note"
                      maxlength="1000"
                      rows="2"
                      :aria-label="`${request.asset_id} 的处理说明`"
                      placeholder="填写已采取的措施或下一步计划"
                    />
                  </label>
                  <span class="muted-text">当前状态：{{ statusLabel(request.status) }}<template v-if="request.handled_by"> · {{ request.handled_by }}</template></span>
                  <details v-if="request.records.length > 1" class="repair-request-history">
                    <summary>查看处理记录（{{ request.records.length }}）</summary>
                    <ol>
                      <li v-for="record in request.records" :key="record.id">
                        {{ dateLabel(record.created_at) }} · {{ record.actor }} · {{ statusLabel(record.status) }}<span v-if="record.note">：{{ record.note }}</span>
                      </li>
                    </ol>
                  </details>
                </div>
              </td>
              <td>
                <button
                  class="btn btn-primary"
                  type="button"
                  :disabled="savingId !== null || !draftFor(request).note.trim()"
                  @click="saveProgress(request)"
                >
                  {{ savingId === request.id ? '正在保存…' : '保存进度' }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<style scoped>
.repair-request-filters label,
.repair-request-edit label {
  display: flex;
  flex-direction: column;
  gap: 5px;
  color: #475569;
  font-size: 12px;
}

.repair-request-empty {
  margin-top: 12px;
}

.repair-request-asset,
.repair-request-edit {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 150px;
}

.repair-request-asset a {
  color: #1d4ed8;
  font-weight: 600;
}

.repair-request-asset span {
  color: #64748b;
  font-size: 12px;
}

.repair-request-description {
  min-width: 180px;
  white-space: pre-wrap;
}

.repair-request-note {
  min-width: 210px;
  resize: vertical;
  font: inherit;
}

.repair-request-history {
  font-size: 12px;
}

.repair-request-history ol {
  padding-left: 18px;
}

.repair-request-error,
.repair-request-notice {
  margin: 12px 0 0;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 13px;
}

.repair-request-error {
  color: #b91c1c;
  background: #fee2e2;
}

.repair-request-notice {
  color: #166534;
  background: #dcfce7;
}
</style>
